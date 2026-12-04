import django.db.models.deletion
from django.db import migrations, models

SEED_DEPARTMENTS = [
    (
        "DEPW",
        "Department of Engineering and Public Works",
        "Handles city road maintenance, asphalt patching, pedestrian sidewalks, curb ramps, and municipal storm drainage systems.",
    ),
    (
        "DPS",
        "Department of Public Services",
        "Manages the Cebu City Street Lighting Division, public streetlamps, open manholes, and municipal utility hazard coordination.",
    ),
    (
        "CCTO",
        "Cebu City Transportation Office",
        "Oversees vehicular and pedestrian traffic management, traffic signal systems, and intersection safety infrastructure.",
    ),
    (
        "CCENRO",
        "Cebu City Environment and Natural Resources Office",
        "Manages urban solid waste and garbage concerns, fallen trees, clearing clearances, and environmental hazard abatement.",
    ),
]

CATEGORY_DEPARTMENT_MAP = [
    (
        "Pothole / Road Damage",
        "Deep potholes, cracked asphalt, or eroded roadway surfaces obstructing safe transit.",
        "DEPW",
    ),
    (
        "Damaged Sidewalk",
        "Broken concrete slabs, missing curb ramps, or unsafe pedestrian walkways.",
        "DEPW",
    ),
    (
        "Clogged Drainage / Flooding",
        "Blocked storm drains, overflowing canals, or standing floodwater on public roads.",
        "DEPW",
    ),
    (
        "Broken Streetlight",
        "Non-functioning, flickering, or damaged public streetlamps creating dark zones.",
        "DPS",
    ),
    (
        "Open Manhole / Utility Hazard",
        "Uncovered manholes, loose utility covers, or sagging/exposed public cables.",
        "DPS",
    ),
    (
        "Traffic Signal Malfunction",
        "Dark, stuck, or mistimed traffic lights and damaged pedestrian crossing signals.",
        "CCTO",
    ),
    (
        "Fallen Tree / Debris",
        "Uprooted trees, fallen branches, or heavy debris blocking streets or sidewalks.",
        "CCENRO",
    ),
    (
        "Garbage / Illegal Dumping",
        "Uncollected garbage piles, illegal dumping sites, or overflowing public waste bins creating sanitation hazards.",
        "CCENRO",
    ),
    (
        "Others",
        "Civic infrastructure or public safety concerns not covered by standard categories; visible across all LGU departments for triage.",
        None,
    ),
]


def seed_departments_and_routing(apps, schema_editor):
    Department = apps.get_model("reports", "Department")
    HazardCategory = apps.get_model("reports", "HazardCategory")

    dept_by_code = {}
    for code, name, description in SEED_DEPARTMENTS:
        dept, _ = Department.objects.update_or_create(
            code=code,
            defaults={"name": name, "description": description},
        )
        dept_by_code[code] = dept

    for cat_name, description, dept_code in CATEGORY_DEPARTMENT_MAP:
        dept = dept_by_code.get(dept_code) if dept_code else None
        category, created = HazardCategory.objects.get_or_create(
            name=cat_name,
            defaults={"description": description, "department": dept},
        )
        if not created:
            category.department = dept
            if not category.description:
                category.description = description
            category.save(update_fields=["department", "description"])


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0003_seed_all_cebu_city_barangays"),
    ]

    operations = [
        migrations.CreateModel(
            name="Department",
            fields=[
                ("department_id", models.AutoField(primary_key=True, serialize=False)),
                ("code", models.CharField(max_length=20, unique=True)),
                ("name", models.CharField(max_length=120, unique=True)),
                ("description", models.TextField(blank=True, null=True)),
            ],
            options={
                "verbose_name_plural": "Departments",
                "db_table": "department",
                "ordering": ["code"],
            },
        ),
        migrations.AddField(
            model_name="hazardcategory",
            name="department",
            field=models.ForeignKey(
                blank=True,
                db_column="department_id",
                null=True,
                on_delete=django.db.models.deletion.SET_NULL,
                related_name="categories",
                to="reports.department",
            ),
        ),
        migrations.RunPython(seed_departments_and_routing, noop_reverse),
    ]
