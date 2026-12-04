from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.management.base import BaseCommand
from django.db import transaction
from django.utils import timezone

from reports.models import (
    Barangay,
    HazardCategory,
    HazardReport,
    PowerUpVote,
    TicketStatusHistory,
)

DEMO_USERS = [
    {
        "username": "citizen_demo",
        "email": "citizen.demo@urbanpulse.ph",
        "first_name": "Juan",
        "last_name": "Dela Cruz",
        "barangay": "Lahug",
        "contact_number": "09171234501",
        "role": "CITIZEN",
        "department": "",
        "is_staff": False,
        "is_superuser": False,
    },
    {
        "username": "citizen_maria",
        "email": "maria.santos@urbanpulse.ph",
        "first_name": "Maria",
        "last_name": "Santos",
        "barangay": "Mabolo",
        "contact_number": "09171234502",
        "role": "CITIZEN",
        "department": "",
        "is_staff": False,
        "is_superuser": False,
    },
    {
        "username": "lgu_admin",
        "email": "admin@urbanpulse.ph",
        "first_name": "Elena",
        "last_name": "Villanueva",
        "barangay": "Capitol Site",
        "contact_number": "09171234510",
        "role": "ADMIN",
        "department": "",
        "is_staff": True,
        "is_superuser": True,
    },
    {
        "username": "staff_depw",
        "email": "depw@cebucity.gov.ph",
        "first_name": "Engr. Marco",
        "last_name": "Navarro",
        "barangay": "Capitol Site",
        "contact_number": "09171234511",
        "role": "ADMIN",
        "department": "DEPW",
        "is_staff": False,
        "is_superuser": False,
    },
    {
        "username": "staff_dps",
        "email": "dps@cebucity.gov.ph",
        "first_name": "Liza",
        "last_name": "Gomez",
        "barangay": "Mabolo",
        "contact_number": "09171234512",
        "role": "ADMIN",
        "department": "DPS",
        "is_staff": False,
        "is_superuser": False,
    },
    {
        "username": "staff_ccto",
        "email": "ccto@cebucity.gov.ph",
        "first_name": "Dante",
        "last_name": "Lim",
        "barangay": "Apas",
        "contact_number": "09171234513",
        "role": "ADMIN",
        "department": "CCTO",
        "is_staff": False,
        "is_superuser": False,
    },
    {
        "username": "staff_ccenro",
        "email": "ccenro@cebucity.gov.ph",
        "first_name": "Rico",
        "last_name": "Bautista",
        "barangay": "Guadalupe",
        "contact_number": "09171234514",
        "role": "ADMIN",
        "department": "CCENRO",
        "is_staff": False,
        "is_superuser": False,
    },
]

DEMO_REPORTS = [
    {
        "reporter": "citizen_demo",
        "barangay": "Lahug",
        "category": "Pothole / Road Damage",
        "landmark_desc": "Corner Salinas Drive near JY Square Mall entrance, deep pothole obstructing the outer right lane.",
        "status": HazardReport.Status.PENDING,
        "created_hours_ago": 18,
        "voters": ["citizen_demo", "citizen_maria"],
        "history": [],
    },
    {
        "reporter": "citizen_maria",
        "barangay": "Mabolo",
        "category": "Broken Streetlight",
        "landmark_desc": "Two consecutive streetlamps dark along Pope John Paul II Avenue across Mabolo Parish.",
        "status": HazardReport.Status.SCHEDULED,
        "created_hours_ago": 52,
        "voters": ["citizen_demo", "citizen_maria"],
        "history": [
            (
                "staff_dps",
                HazardReport.Status.PENDING,
                HazardReport.Status.REVIEW,
                "Logged by DPS Street Lighting Division for field bulb inspection.",
                46,
            ),
            (
                "staff_dps",
                HazardReport.Status.REVIEW,
                HazardReport.Status.SCHEDULED,
                "Bucket truck crew scheduled for LED fixture replacement this week.",
                30,
            ),
        ],
    },
    {
        "reporter": "citizen_demo",
        "barangay": "Banilad",
        "category": "Open Manhole / Utility Hazard",
        "landmark_desc": "Missing iron manhole cover near Gov. M. Cuenco Avenue pedestrian crossing beside Banilad Town Centre.",
        "status": HazardReport.Status.REVIEW,
        "created_hours_ago": 36,
        "voters": ["citizen_maria"],
        "history": [
            (
                "staff_depw",
                HazardReport.Status.PENDING,
                HazardReport.Status.PENDING,
                "Rerouted from Pothole / Road Damage (DEPW) to Open Manhole / Utility Hazard (DPS): Uncovered utility manhole requires DPS containment.",
                32,
            ),
            (
                "staff_dps",
                HazardReport.Status.PENDING,
                HazardReport.Status.REVIEW,
                "Temporary safety barricades placed; coordinating replacement cover.",
                24,
            ),
        ],
    },
    {
        "reporter": "citizen_maria",
        "barangay": "Capitol Site",
        "category": "Traffic Signal Malfunction",
        "landmark_desc": "Northbound traffic light stuck on flashing amber at Osmena Boulevard and Escario Street intersection.",
        "status": HazardReport.Status.RESOLVED,
        "created_hours_ago": 72,
        "voters": ["citizen_demo", "citizen_maria"],
        "history": [
            (
                "staff_ccto",
                HazardReport.Status.PENDING,
                HazardReport.Status.REVIEW,
                "CCTO traffic enforcers deployed to manage intersection manually.",
                70,
            ),
            (
                "staff_ccto",
                HazardReport.Status.REVIEW,
                HazardReport.Status.RESOLVED,
                "Signal controller board replaced and intersection timing restored to normal.",
                60,
            ),
        ],
    },
    {
        "reporter": "citizen_demo",
        "barangay": "Guadalupe",
        "category": "Garbage / Illegal Dumping",
        "landmark_desc": "Uncollected mixed solid waste bags accumulating near V. Rama Avenue corner Guadalupe Public Market.",
        "status": HazardReport.Status.RESOLVED,
        "created_hours_ago": 48,
        "voters": ["citizen_demo"],
        "history": [
            (
                "staff_ccenro",
                HazardReport.Status.PENDING,
                HazardReport.Status.SCHEDULED,
                "Assigned to CCENRO sanitation haulers for early morning clearing.",
                40,
            ),
            (
                "staff_ccenro",
                HazardReport.Status.SCHEDULED,
                HazardReport.Status.RESOLVED,
                "Area cleared, sanitized, and signage posted against illegal dumping.",
                30,
            ),
        ],
    },
    {
        "reporter": "citizen_maria",
        "barangay": "Apas",
        "category": "Clogged Drainage / Flooding",
        "landmark_desc": "Blocked roadside storm inlet causing knee-deep water pooling outside IT Park pedestrian gate during heavy rain.",
        "status": HazardReport.Status.RESOLVED,
        "created_hours_ago": 96,
        "voters": ["citizen_demo", "citizen_maria"],
        "history": [
            (
                "staff_depw",
                HazardReport.Status.PENDING,
                HazardReport.Status.SCHEDULED,
                "Scheduled DEPW declogging crew and vac truck inspection.",
                84,
            ),
            (
                "staff_depw",
                HazardReport.Status.SCHEDULED,
                HazardReport.Status.RESOLVED,
                "Storm drain desilted and grating cleared; stormwater now drains properly.",
                68,
            ),
        ],
    },
    {
        "reporter": "citizen_demo",
        "barangay": "Talamban",
        "category": "Fallen Tree / Debris",
        "landmark_desc": "Heavy acacia branch snapped across the northbound sidewalk near Talamban Elementary School.",
        "status": HazardReport.Status.PENDING,
        "created_hours_ago": 10,
        "voters": ["citizen_maria"],
        "history": [],
    },
    {
        "reporter": "citizen_maria",
        "barangay": "Labangon",
        "category": "Others",
        "landmark_desc": "Loose corrugated metal sheet hanging from pedestrian waiting shed roof along Katipunan Street.",
        "status": HazardReport.Status.PENDING,
        "created_hours_ago": 6,
        "voters": ["citizen_demo"],
        "history": [],
    },
]


class Command(BaseCommand):
    help = "Seed idempotent demo accounts (Citizen + LGU Admin/Department Staff) and sample Cebu City hazard reports."

    def add_arguments(self, parser):
        parser.add_argument(
            "--password",
            default="UrbanPulse@2026",
            help="Password applied when creating demo test accounts (default: UrbanPulse@2026).",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        User = get_user_model()
        password = options["password"]
        now = timezone.now()

        users_by_name = {}
        created_users = 0
        for spec in DEMO_USERS:
            user, created = User.objects.get_or_create(
                username=spec["username"],
                defaults={
                    "email": spec["email"],
                    "first_name": spec["first_name"],
                    "last_name": spec["last_name"],
                    "barangay": spec["barangay"],
                    "contact_number": spec["contact_number"],
                    "role": spec["role"],
                    "department": spec["department"],
                    "is_staff": spec["is_staff"],
                    "is_superuser": spec["is_superuser"],
                },
            )
            if created:
                user.set_password(password)
                user.save()
                created_users += 1
            users_by_name[spec["username"]] = user

        created_reports = 0
        for spec in DEMO_REPORTS:
            barangay = Barangay.objects.get(name=spec["barangay"])
            category = HazardCategory.objects.get(name=spec["category"])
            reporter = users_by_name[spec["reporter"]]

            report, created = HazardReport.objects.get_or_create(
                barangay=barangay,
                category=category,
                landmark_desc=spec["landmark_desc"],
                defaults={
                    "user": reporter,
                    "status": spec["status"],
                },
            )
            if created:
                created_reports += 1
                created_at = now - timedelta(hours=spec["created_hours_ago"])
                HazardReport.objects.filter(pk=report.pk).update(created_at=created_at)

                for voter_username in spec["voters"]:
                    PowerUpVote.objects.get_or_create(
                        user=users_by_name[voter_username],
                        report=report,
                    )

                for actor_username, old_s, new_s, remarks, hours_ago in spec["history"]:
                    log = TicketStatusHistory.objects.create(
                        report=report,
                        changed_by=users_by_name[actor_username],
                        old_status=old_s,
                        new_status=new_s,
                        remarks=remarks,
                    )
                    TicketStatusHistory.objects.filter(pk=log.pk).update(
                        changed_at=now - timedelta(hours=hours_ago)
                    )

        self.stdout.write(
            self.style.SUCCESS(
                f"Demo seed complete: {created_users} new account(s), {created_reports} new report(s)."
            )
        )
