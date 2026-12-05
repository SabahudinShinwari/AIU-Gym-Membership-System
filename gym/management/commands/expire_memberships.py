from django.core.management.base import BaseCommand
from django.utils import timezone

from gym.models import Membership


class Command(BaseCommand):
	help = 'Mark active memberships as expired when their end date has passed.'

	def handle(self, *args, **options):
		updated_count = Membership.objects.filter(
			status='ACTIVE',
			end_date__lt=timezone.localdate(),
		).update(status='EXPIRED')
		self.stdout.write(
			self.style.SUCCESS(f'Expired {updated_count} membership(s).')
		)
