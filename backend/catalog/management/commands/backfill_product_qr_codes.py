"""
Idempotent management command to backfill missing qr_code_id values
on existing Product records with collision handling.
"""

from django.core.management.base import BaseCommand
from django.db import IntegrityError, transaction
from django.db.models import Q

from catalog.models import Product, generate_unique_qr_code_id


class Command(BaseCommand):
    help = 'Backfill permanent unique qr_code_id values for existing products missing one.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--dry-run',
            action='store_true',
            help='Report how many products need a qr_code_id without writing to the database.',
        )

    def handle(self, *args, **options):
        dry_run = bool(options.get('dry_run'))
        missing_qs = Product.objects.filter(
            Q(qr_code_id__isnull=True) | Q(qr_code_id='')
        ).order_by('id')
        missing_ids = list(missing_qs.values_list('id', flat=True))

        if not missing_ids:
            self.stdout.write(
                self.style.SUCCESS('All products already have a qr_code_id. Updated 0 products.')
            )
            return

        if dry_run:
            self.stdout.write(
                f'[DRY RUN] {len(missing_ids)} product(s) would receive a qr_code_id.'
            )
            return

        existing_codes = set(
            Product.objects.exclude(qr_code_id__isnull=True)
            .exclude(qr_code_id='')
            .values_list('qr_code_id', flat=True)
        )

        updated_count = 0
        skipped_count = 0

        for product_id in missing_ids:
            assigned = False
            for _attempt in range(10):
                candidate = generate_unique_qr_code_id(existing_codes=existing_codes)
                try:
                    with transaction.atomic():
                        rows_updated = Product.objects.filter(
                            pk=product_id
                        ).filter(
                            Q(qr_code_id__isnull=True) | Q(qr_code_id='')
                        ).update(qr_code_id=candidate)
                    if rows_updated == 1:
                        existing_codes.add(candidate)
                        updated_count += 1
                    else:
                        # Another process already assigned one; keep idempotent.
                        skipped_count += 1
                    assigned = True
                    break
                except IntegrityError:
                    # Collision with concurrent writer; fetch/skip this candidate and retry.
                    existing_codes.add(candidate)
                    continue

            if not assigned:
                raise RuntimeError(
                    f'Failed to assign unique qr_code_id to product id={product_id} after retries.'
                )

        self.stdout.write(
            self.style.SUCCESS(
                f'Backfill complete: updated {updated_count} product(s), skipped {skipped_count}.'
            )
        )
