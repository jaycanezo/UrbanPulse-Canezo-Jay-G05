from django.db import migrations

CEBU_CITY_BARANGAYS = [
    # North District (46)
    ("Adlaon", "NORTH"),
    ("Agsungot", "NORTH"),
    ("Apas", "NORTH"),
    ("Bacayan", "NORTH"),
    ("Banilad", "NORTH"),
    ("Binaliw", "NORTH"),
    ("Budlaan", "NORTH"),
    ("Busay", "NORTH"),
    ("Cambinocot", "NORTH"),
    ("Camputhaw", "NORTH"),
    ("Capitol Site", "NORTH"),
    ("Carreta", "NORTH"),
    ("Cogon Ramos", "NORTH"),
    ("Day-as", "NORTH"),
    ("Ermita", "NORTH"),
    ("Guba", "NORTH"),
    ("Hipodromo", "NORTH"),
    ("Kalubihan", "NORTH"),
    ("Kamagayan", "NORTH"),
    ("Kasambagan", "NORTH"),
    ("Lahug", "NORTH"),
    ("Lorega San Miguel", "NORTH"),
    ("Lusaran", "NORTH"),
    ("Luz", "NORTH"),
    ("Mabini", "NORTH"),
    ("Mabolo", "NORTH"),
    ("Malubog", "NORTH"),
    ("Pahina Central", "NORTH"),
    ("Pari-an", "NORTH"),
    ("Paril", "NORTH"),
    ("Pit-os", "NORTH"),
    ("Pulangbato", "NORTH"),
    ("Sambag I", "NORTH"),
    ("Sambag II", "NORTH"),
    ("San Antonio", "NORTH"),
    ("San Jose", "NORTH"),
    ("San Roque", "NORTH"),
    ("Santa Cruz", "NORTH"),
    ("Santo Niño", "NORTH"),
    ("Sirao", "NORTH"),
    ("T. Padilla", "NORTH"),
    ("Talamban", "NORTH"),
    ("Taptap", "NORTH"),
    ("Tejero", "NORTH"),
    ("Tinago", "NORTH"),
    ("Zapatera", "NORTH"),
    # South District (34)
    ("Babag", "SOUTH"),
    ("Basak Pardo", "SOUTH"),
    ("Basak San Nicolas", "SOUTH"),
    ("Bonbon", "SOUTH"),
    ("Buhisan", "SOUTH"),
    ("Bulacao", "SOUTH"),
    ("Buot", "SOUTH"),
    ("Calamba", "SOUTH"),
    ("Cogon Pardo", "SOUTH"),
    ("Duljo Fatima", "SOUTH"),
    ("Guadalupe", "SOUTH"),
    ("Inayawan", "SOUTH"),
    ("Kalunasan", "SOUTH"),
    ("Kinasang-an Pardo", "SOUTH"),
    ("Labangon", "SOUTH"),
    ("Mambaling", "SOUTH"),
    ("Pahina San Nicolas", "SOUTH"),
    ("Pamutan", "SOUTH"),
    ("Pardo", "SOUTH"),
    ("Pasil", "SOUTH"),
    ("Pung-ol Sibugay", "SOUTH"),
    ("Punta Princesa", "SOUTH"),
    ("Quiot", "SOUTH"),
    ("San Nicolas Proper", "SOUTH"),
    ("Sapangdaku", "SOUTH"),
    ("Sawang Calero", "SOUTH"),
    ("Sinsin", "SOUTH"),
    ("Suba", "SOUTH"),
    ("Sudlon I", "SOUTH"),
    ("Sudlon II", "SOUTH"),
    ("Tabunan", "SOUTH"),
    ("Tagba-o", "SOUTH"),
    ("Tisa", "SOUTH"),
    ("Toong", "SOUTH"),
]


def seed_all_cebu_city_barangays(apps, schema_editor):
    Barangay = apps.get_model("reports", "Barangay")
    for name, district_code in CEBU_CITY_BARANGAYS:
        Barangay.objects.get_or_create(name=name, defaults={"district_code": district_code})


def noop_reverse(apps, schema_editor):
    pass


class Migration(migrations.Migration):

    dependencies = [
        ("reports", "0002_seed_lookup_data"),
    ]

    operations = [
        migrations.RunPython(seed_all_cebu_city_barangays, noop_reverse),
    ]
