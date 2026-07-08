import time
import traceback
from sqlalchemy.orm import Session
from sqlalchemy import desc
from uuid import UUID
from typing import List
from datetime import datetime, timezone
from app.core.config import settings
from app.db.database import SessionLocal
from fastapi import BackgroundTasks
from app.services.subscriber_service import retrieve_all_emails, retrieve_subscribers_for_email
from app.services.newsletter_styling import make_email_safe_html
from app.schemas.newsletter_schemas import NewsletterCreate, NewsletterUpdate, NewsletterSchema, SendStatusEnum
from app.models.newsletter_model import Newsletter
from app.exceptions.handler import (
    ConflictException,
    NotFoundException,
    BadRequestException
)
import smtplib
from email.mime.text import MIMEText
from email.mime.multipart import MIMEMultipart

def create_newsletter(newsletter: NewsletterCreate, db: Session, background_tasks: BackgroundTasks) -> NewsletterSchema:
    if db.query(Newsletter).filter(Newsletter.slug == newsletter.slug).first():
        raise ConflictException(f"Newsletter with title {newsletter.title} already exists")

    db_newsletter = Newsletter(**newsletter.model_dump())

    if newsletter.status == "published":
        db_newsletter.published_at = datetime.now(tz=timezone.utc)
        db_newsletter.send_status = SendStatusEnum.sending

    db.add(db_newsletter)
    db.commit()
    db.refresh(db_newsletter)

    if newsletter.status == "published":
        background_tasks.add_task(
            send_email,
            newsletter_uuid=db_newsletter.uuid,
            thumbnail=newsletter.thumbnail,
            subject=newsletter.title,
            html_content=newsletter.content,
            slug=newsletter.slug,
            published_at=db_newsletter.published_at,
            recipients=retrieve_subscribers_for_email(db=db),
        )

    return db_newsletter

def retrieve_newsletter_by_slug(slug: str, db: Session) -> NewsletterSchema:
    db_newsletter = db.query(Newsletter).filter(Newsletter.slug == slug).first()
    if not db_newsletter:
        raise NotFoundException(f"Newsletter with slug: {slug} not found")

    return db_newsletter

def retrieve_newsletter_send_status(uuid: UUID, db: Session) -> Newsletter:
    db_newsletter = db.query(Newsletter).filter(Newsletter.uuid == uuid).first()
    if not db_newsletter:
        raise NotFoundException(f"Newsletter with UUID: {uuid} not found")
    return db_newsletter

def retrieve_draft_newsletters(db: Session) -> NewsletterSchema:
    drafts = db.query(Newsletter).filter(Newsletter.status == "draft").all()
    return drafts

def retrieve_archive_newsletters(db: Session, skip: int = 0, limit: int = 10) -> List[NewsletterSchema]:
    archive = (
        db.query(Newsletter)
        .filter(Newsletter.status == "published")
        .order_by(desc(Newsletter.published_at))
        .offset(skip)
        .limit(limit)
        .all()
    )
    return archive

def update_newsletter(slug: str, newsletter: NewsletterUpdate, db: Session, background_tasks: BackgroundTasks) -> NewsletterSchema:
    db_newsletter = db.query(Newsletter).filter(Newsletter.slug == slug).first()
    if not db_newsletter:
        raise NotFoundException(f"Newsletter with slug: {slug} not found")

    db_newsletter.title = newsletter.title
    db_newsletter.content = newsletter.content
    db_newsletter.slug = newsletter.slug
    db_newsletter.thumbnail = newsletter.thumbnail
    db_newsletter.status = newsletter.status

    should_send = newsletter.status == "published" and db_newsletter.published_at is None
    if should_send:
        db_newsletter.published_at = datetime.now(tz=timezone.utc)
        db_newsletter.send_status = SendStatusEnum.sending

    db.commit()
    db.refresh(db_newsletter)

    if should_send:
        background_tasks.add_task(
            send_email,
            newsletter_uuid=db_newsletter.uuid,
            thumbnail=newsletter.thumbnail,
            subject=newsletter.title,
            html_content=newsletter.content,
            slug=newsletter.slug,
            published_at=db_newsletter.published_at,
            recipients=retrieve_subscribers_for_email(db=db),
        )

    return db_newsletter

def delete_newsletter(uuid: UUID, db: Session) -> None:
    db_newsletter = db.query(Newsletter).filter(Newsletter.uuid == uuid).first()
    if not db_newsletter:
        raise NotFoundException(f"Newsletter with UUID: {uuid} not found")

    db.delete(db_newsletter)
    db.commit()
    return None

def _build_unsubscribe_footer(uuid: str) -> str:
    unsubscribe_url = f"{settings.FRONTEND_URL}/unsubscribe/{uuid}"
    return f"""
    <table width="100%" cellpadding="0" cellspacing="0" role="presentation"
           style="margin-top:32px; border-top:1px solid #e5e5e5; padding-top:16px;">
      <tr>
        <td style="text-align:center; font-size:11px; color:#999; font-family:Helvetica,Arial,sans-serif;">
          You are receiving this because you subscribed to SyncUp Newsletter.<br/>
          <a href="{unsubscribe_url}"
             style="color:#999; text-decoration:underline; font-size:11px;">
            Unsubscribe
          </a>
        </td>
      </tr>
    </table>
    """

def send_email(
    newsletter_uuid,
    thumbnail: str,
    subject: str,
    html_content: str,
    slug: str,
    published_at: datetime,
    recipients: List[tuple]
):
    db = SessionLocal()
    db_newsletter = None  # defined up-front so the outer except can always safely reference it
    try:
        db_newsletter = db.query(Newsletter).filter(Newsletter.uuid == newsletter_uuid).first()

        pub_date_str = published_at.strftime("%B %d, %Y") if published_at else ""

        header_html = f"""
        <table width="100%" cellpadding="0" cellspacing="0" role="presentation" style="margin-bottom:20px;">
          <tr>
            <td style="text-align:left; width:50%;"></td>
            <td style="text-align:right; width:50%; font-size:12px; color:#777;">
              {pub_date_str}
              {f' | <a href="{settings.FRONTEND_URL}/newsletter/{slug}" style="color:#0b6e99; text-decoration:none;">Read Online</a>' if slug else ""}
            </td>
          </tr>
          <tr>
            <td colspan="2" style="text-align:left; padding-top:15px;">
              <h1 style="font-size:24px; font-weight:bold; margin:0; color:#333;">{subject}</h1>
              {f'<img src="{thumbnail}" alt="Thumbnail" style="max-width:100%; height:auto; border-radius:6px; margin-top:12px;" />' if thumbnail else ""}
            </td>
          </tr>
        </table>
        """

        send_rate = settings.SMTP_MAX_SEND_RATE or 1
        min_interval = 1.0 / send_rate
        sent_count = 0
        failed_count = 0

        if db_newsletter:
            db_newsletter.total_recipients = len(recipients)
            db.commit()

        if not recipients:
            print(f"Newsletter '{subject}': no recipients found — nothing to send")

        with smtplib.SMTP(settings.SMTP_SERVER, settings.SMTP_PORT) as server:
            server.starttls()
            server.login(settings.ADMIN_EMAIL, settings.SMTP_PASSWORD)
            print("Connected and authenticated successfully!")

            for uuid, email in recipients:
                start = time.monotonic()
                try:
                    footer_html = _build_unsubscribe_footer(uuid)
                    full_html = header_html + html_content + footer_html
                    wrapped_html = make_email_safe_html(full_html)

                    msg = MIMEMultipart()
                    msg["From"] = settings.ADMIN_EMAIL
                    msg["To"] = email
                    msg["Subject"] = subject
                    msg.attach(MIMEText(wrapped_html, "html"))

                    server.sendmail(settings.ADMIN_EMAIL, email, msg.as_string())
                    sent_count += 1
                except smtplib.SMTPException as e:
                    print(f"SMTP send failed for {email}: {e}")
                    failed_count += 1
                except Exception:
                    print(traceback.format_exc())
                    failed_count += 1

                elapsed = time.monotonic() - start
                if elapsed < min_interval:
                    time.sleep(min_interval - elapsed)

        if db_newsletter:
            db_newsletter.sent_count = sent_count
            db_newsletter.failed_count = failed_count
            db_newsletter.send_status = (
                SendStatusEnum.sent if sent_count > 0 and failed_count == 0 else SendStatusEnum.failed
            )
            db.commit()

        if failed_count:
            print(f"Newsletter '{subject}': {failed_count} of {len(recipients)} sends failed")
        else:
            print(f"Newsletter '{subject}': all {sent_count} emails sent successfully")

    except TimeoutError:
        print("SMTP connection timed out — check SMTP_SERVER, SMTP_PORT, and firewall settings")
        if db_newsletter:
            db_newsletter.send_status = SendStatusEnum.failed
            db.commit()
    except smtplib.SMTPAuthenticationError:
        print("SMTP authentication failed — check ADMIN_EMAIL and SMTP_PASSWORD")
        if db_newsletter:
            db_newsletter.send_status = SendStatusEnum.failed
            db.commit()
    except Exception:
        print(traceback.format_exc())
        if db_newsletter:
            try:
                db_newsletter.send_status = SendStatusEnum.failed
                db.commit()
            except Exception:
                print(traceback.format_exc())

    finally:
        db.close()