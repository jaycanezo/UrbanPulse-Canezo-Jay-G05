from pathlib import Path

from django.conf import settings
from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand, CommandError

from reports.models import ReportAttachment
from urbanpulse.storage import SupabaseStorage


class Command(BaseCommand):
    help = "Migrate existing local media/ profile photos and hazard attachments to Supabase Storage."

    def add_arguments(self, parser):
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Preview which local files would be uploaded without modifying Supabase Storage.",
        )

    def handle(self, *args, **options):
        dry_run = options["dry_run"]
        if not (
            settings.SUPABASE_URL and settings.SUPABASE_KEY and settings.SUPABASE_STORAGE_BUCKET
        ):
            raise CommandError(
                "SUPABASE_URL, SUPABASE_KEY, and SUPABASE_STORAGE_BUCKET must be configured in .env "
                "before running migrate_media_to_supabase."
            )

        storage = SupabaseStorage()
        media_root = Path(settings.MEDIA_ROOT)
        User = get_user_model()

        records = [
            ("profile_photo", user, "profile_photo")
            for user in User.objects.exclude(profile_photo="").exclude(profile_photo__isnull=True)
        ] + [
            ("report_attachment", att, "file_url")
            for att in ReportAttachment.objects.exclude(file_url="").exclude(file_url__isnull=True)
        ]

        uploaded = 0
        skipped = 0
        missing = 0

        for label, instance, field_name in records:
            field_file = getattr(instance, field_name)
            raw_name = (field_file.name or "").strip()
            if not raw_name or raw_name.startswith(("http://", "https://")):
                skipped += 1
                continue

            normalized_key = storage._normalize_name(raw_name)
            local_path = media_root / Path(normalized_key)
            if not local_path.is_file():
                missing += 1
                self.stdout.write(
                    self.style.WARNING(f"[MISSING LOCAL] {label} #{instance.pk}: {local_path}")
                )
                continue

            if not dry_run and storage.exists(normalized_key):
                skipped += 1
                self.stdout.write(f"[ALREADY REMOTE] {label} #{instance.pk}: {normalized_key}")
            elif dry_run:
                uploaded += 1
                self.stdout.write(f"[DRY RUN] Would upload {local_path} -> {normalized_key}")
                continue
            else:
                payload = local_path.read_bytes()
                storage.upload_bytes(normalized_key, payload)
                uploaded += 1
                self.stdout.write(
                    self.style.SUCCESS(
                        f"[UPLOADED] {label} #{instance.pk}: {normalized_key} -> {storage.url(normalized_key)}"
                    )
                )

            if raw_name != normalized_key and not dry_run:
                setattr(instance, field_name, normalized_key)
                instance.save(update_fields=[field_name])

        summary = (
            f"Done ({'dry-run' if dry_run else 'live'}): "
            f"{uploaded} uploaded, {skipped} skipped, {missing} missing locally."
        )
        self.stdout.write(self.style.SUCCESS(summary))
