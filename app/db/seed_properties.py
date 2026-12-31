"""
Seed script — inserts 25 sample properties into the `properties` table.

Run once after migrations:
    python -m app.db.seed_properties

Covers:
  - 6 Cairo New / Fifth Settlement (التجمع)
  - 5 Sheikh Zayed / 6th October
  - 4 Maadi
  - 3 Zamalek
  - 4 Rehab / Madinaty
  - 3 North Coast (Sahel) — investor/holiday segment
"""

import asyncio
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import AsyncSessionLocal
from app.models.enums import PropertyStatus, PropertyType
from app.models.property import Property

SEED_DATA = [
    # ── التجمع الخامس / New Cairo ──────────────────────────────────────────
    {
        "title": "شقة 3 غرف في كمبوند ستون بارك — التجمع الخامس",
        "area": "التجمع الخامس",
        "area_aliases": "New Cairo,Fifth Settlement,التجمع",
        "compound": "Stone Park",
        "district": "القاهرة الجديدة",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 165,
        "price_egp": 3_200_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
        "description": "شقة بالتشطيب الكامل، إطلالة على الحديقة، موقف سيارة",
    },
    {
        "title": "شقة 4 غرف لوكس — التجمع الخامس — كمبوند بالم هيلز",
        "area": "التجمع الخامس",
        "area_aliases": "New Cairo,Fifth Settlement,Palm Hills",
        "compound": "Palm Hills New Cairo",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 220,
        "price_egp": 5_500_000,
        "price_negotiable": True,
        "immediate_delivery": False,
        "delivery_date": "Q2 2027",
        "status": PropertyStatus.AVAILABLE,
        "description": "تشطيب سوبر لوكس، غرفة غسيل، بانوراما كاملة",
    },
    {
        "title": "شقة 3 غرف — مدينة المستقبل — بجوار التجمع",
        "area": "مدينة المستقبل",
        "area_aliases": "Mostakbal City,التجمع,New Cairo",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 145,
        "price_egp": 2_400_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "فيلا توين هاوس 4 غرف — التجمع الخامس",
        "area": "التجمع الخامس",
        "area_aliases": "New Cairo,Fifth Settlement",
        "compound": "Uptown Cairo",
        "property_type": PropertyType.TOWNHOUSE,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 310,
        "price_egp": 8_900_000,
        "price_negotiable": False,
        "has_garden": True,
        "immediate_delivery": False,
        "delivery_date": "Q4 2026",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "دوبلكس 3 غرف — المقطم / خلف التجمع",
        "area": "المقطم",
        "area_aliases": "Mokattam,القاهرة الجديدة",
        "property_type": PropertyType.DUPLEX,
        "bedrooms": 3,
        "bathrooms": 3,
        "area_sqm": 190,
        "price_egp": 3_800_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 2 غرف — الرحاب — بالقرب من التجمع",
        "area": "الرحاب",
        "area_aliases": "Rehab,Rehab City,التجمع,New Cairo",
        "compound": "Rehab City",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 2,
        "bathrooms": 1,
        "area_sqm": 110,
        "price_egp": 1_850_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    # ── الشيخ زايد / أكتوبر ───────────────────────────────────────────────
    {
        "title": "شقة 3 غرف — كمبوند بيفرلي هيلز — الشيخ زايد",
        "area": "الشيخ زايد",
        "area_aliases": "Sheikh Zayed,6 October,6th October,أكتوبر",
        "compound": "Beverly Hills",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 170,
        "price_egp": 3_500_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "فيلا مستقلة 5 غرف — الشيخ زايد — حي الياسمين",
        "area": "الشيخ زايد",
        "area_aliases": "Sheikh Zayed,6 October",
        "property_type": PropertyType.VILLA,
        "bedrooms": 5,
        "bathrooms": 4,
        "area_sqm": 450,
        "price_egp": 14_000_000,
        "price_negotiable": True,
        "has_garden": True,
        "has_pool": True,
        "immediate_delivery": False,
        "delivery_date": "Q1 2027",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 3 غرف — مدينة أكتوبر — كمبوند وادي دجلة",
        "area": "مدينة 6 أكتوبر",
        "area_aliases": "6 October,6th October,الشيخ زايد,Sheikh Zayed",
        "compound": "Wadi Degla",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 155,
        "price_egp": 2_900_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 4 غرف — الشيخ زايد — بيت الوطن",
        "area": "الشيخ زايد",
        "area_aliases": "Sheikh Zayed,Beit Al Watan,6 October",
        "compound": "Beit Al Watan",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 200,
        "price_egp": 4_200_000,
        "price_negotiable": False,
        "immediate_delivery": False,
        "delivery_date": "Q3 2026",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "تاون هاوس 4 غرف — زايد 2000",
        "area": "الشيخ زايد",
        "area_aliases": "Sheikh Zayed,Zayed 2000,6 October",
        "compound": "Zayed 2000",
        "property_type": PropertyType.TOWNHOUSE,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 280,
        "price_egp": 7_500_000,
        "price_negotiable": True,
        "has_garden": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    # ── المعادي ───────────────────────────────────────────────────────────────
    {
        "title": "شقة 3 غرف — المعادي الجديدة — بالقرب من المترو",
        "area": "المعادي",
        "area_aliases": "Maadi,New Maadi,المعادي الجديدة",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 150,
        "price_egp": 4_000_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 2 غرف — دجلة — المعادي",
        "area": "المعادي",
        "area_aliases": "Maadi,Degla,دجلة المعادي",
        "district": "دجلة",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 2,
        "bathrooms": 1,
        "area_sqm": 120,
        "price_egp": 2_800_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "فيلا 5 غرف — المعادي الكبرى",
        "area": "المعادي",
        "area_aliases": "Maadi,Old Maadi,Maadi El Kobra",
        "property_type": PropertyType.VILLA,
        "bedrooms": 5,
        "bathrooms": 4,
        "area_sqm": 400,
        "price_egp": 18_000_000,
        "price_negotiable": True,
        "has_garden": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 4 غرف — كورنيش المعادي — إطلالة على النيل",
        "area": "المعادي",
        "area_aliases": "Maadi,Corniche El Maadi,كورنيش",
        "district": "كورنيش المعادي",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 240,
        "price_egp": 9_500_000,
        "price_negotiable": False,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    # ── الزمالك ───────────────────────────────────────────────────────────────
    {
        "title": "شقة 3 غرف — الزمالك — شارع حسن صبري",
        "area": "الزمالك",
        "area_aliases": "Zamalek,Hassan Sabry",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 185,
        "price_egp": 7_000_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "بنت هاوس 4 غرف — الزمالك — إطلالة على النيل",
        "area": "الزمالك",
        "area_aliases": "Zamalek,Nile View",
        "property_type": PropertyType.PENTHOUSE,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 280,
        "floor": 12,
        "price_egp": 15_000_000,
        "price_negotiable": False,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 2 غرف — الزمالك — هادئة وقريبة من النادي",
        "area": "الزمالك",
        "area_aliases": "Zamalek,Gezira Club",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 2,
        "bathrooms": 2,
        "area_sqm": 130,
        "price_egp": 5_200_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    # ── الرحاب / مدينتي ───────────────────────────────────────────────────────
    {
        "title": "شقة 3 غرف — مدينتي — المرحلة الثانية",
        "area": "مدينتي",
        "area_aliases": "Madinaty,Rehab,الرحاب",
        "compound": "Madinaty",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 155,
        "price_egp": 2_700_000,
        "price_negotiable": True,
        "immediate_delivery": False,
        "delivery_date": "Q1 2027",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 4 غرف — مدينتي — إطلالة على الجولف",
        "area": "مدينتي",
        "area_aliases": "Madinaty,Golf View",
        "compound": "Madinaty",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 210,
        "price_egp": 4_500_000,
        "price_negotiable": False,
        "immediate_delivery": False,
        "delivery_date": "Q4 2026",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "تاون هاوس 4 غرف — الرحاب الجديدة",
        "area": "الرحاب",
        "area_aliases": "Rehab,New Rehab,Madinaty,مدينتي",
        "compound": "New Rehab",
        "property_type": PropertyType.TOWNHOUSE,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 260,
        "price_egp": 6_800_000,
        "price_negotiable": True,
        "has_garden": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شقة 2 غرف — الرحاب — مناسبة للشباب",
        "area": "الرحاب",
        "area_aliases": "Rehab,Rehab City,مدينتي",
        "compound": "Rehab City",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 2,
        "bathrooms": 1,
        "area_sqm": 100,
        "price_egp": 1_600_000,
        "price_negotiable": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
    },
    # ── الساحل الشمالي ────────────────────────────────────────────────────────
    {
        "title": "شاليه 3 غرف — الساحل الشمالي — كمبوند سيدي عبد الرحمن",
        "area": "الساحل الشمالي",
        "area_aliases": "North Coast,Sahel,Sidi Abd El Rahman,ساحل",
        "compound": "Hacienda Bay",
        "property_type": PropertyType.APARTMENT,
        "bedrooms": 3,
        "bathrooms": 2,
        "area_sqm": 130,
        "price_egp": 3_900_000,
        "price_negotiable": True,
        "has_pool": True,
        "immediate_delivery": True,
        "delivery_date": "تسليم فوري",
        "status": PropertyStatus.AVAILABLE,
        "description": "شاليه مفروش بالكامل، إطلالة على البحر، مناسب للاستثمار والسكن الصيفي",
    },
    {
        "title": "فيلا 4 غرف — مرسى مطروح — سيدي عبد الرحمن",
        "area": "الساحل الشمالي",
        "area_aliases": "North Coast,Sahel,Marsa Matrouh,ساحل",
        "compound": "Marassi",
        "property_type": PropertyType.VILLA,
        "bedrooms": 4,
        "bathrooms": 3,
        "area_sqm": 290,
        "price_egp": 9_000_000,
        "price_negotiable": True,
        "has_garden": True,
        "has_pool": True,
        "immediate_delivery": False,
        "delivery_date": "صيف 2027",
        "status": PropertyStatus.AVAILABLE,
    },
    {
        "title": "شاليه 2 غرف — العلمين الجديدة — الساحل",
        "area": "العلمين الجديدة",
        "area_aliases": "Alamein,New Alamein,North Coast,Sahel,الساحل",
        "property_type": PropertyType.STUDIO,
        "bedrooms": 2,
        "bathrooms": 1,
        "area_sqm": 85,
        "price_egp": 1_400_000,
        "price_negotiable": True,
        "immediate_delivery": False,
        "delivery_date": "Q2 2027",
        "status": PropertyStatus.AVAILABLE,
        "description": "مناسب للاستثمار وإعادة الإيجار في موسم الصيف",
    },
]


async def seed(db: AsyncSession) -> int:
    """Insert seed properties. Skips if table already has data. Returns count inserted."""
    from sqlalchemy import func, select

    count_result = await db.execute(select(func.count(Property.id)))
    existing = count_result.scalar_one()

    if existing > 0:
        print(f"[seed] {existing} properties already in DB — skipping seed.")
        return 0

    inserted = 0
    for row in SEED_DATA:
        prop = Property(id=uuid.uuid4(), **row)
        db.add(prop)
        inserted += 1

    await db.commit()
    print(f"[seed] Inserted {inserted} sample properties.")
    return inserted


async def main() -> None:
    async with AsyncSessionLocal() as db:
        await seed(db)


if __name__ == "__main__":
    asyncio.run(main())
