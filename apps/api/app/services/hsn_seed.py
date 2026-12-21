"""Hand-curated Indian GST 2.0 (22 Sept 2025) HSN/SAC rate master (~42 common codes)."""

from datetime import date
from decimal import Decimal

GST_2_0_DATE = date(2025, 9, 22)

# (hsn_code, description, rate_percent, category_hint)
HSN_RATE_SEED: list[tuple[str, str, Decimal, str]] = [
    # --- 0% Nil-Rated Essentials (Kirana & Healthcare) ---
    ("0401", "Fresh milk and cream (unconcentrated, unsweetened)", Decimal("0.00"), "kirana"),
    ("0403", "Curd, lassi, buttermilk (unbranded/fresh)", Decimal("0.00"), "kirana"),
    ("040610", "Fresh paneer / chhena (pre-packaged and labeled)", Decimal("0.00"), "kirana"),
    ("0701", "Fresh vegetables and potatoes", Decimal("0.00"), "kirana"),
    ("0703", "Onions, shallots, garlic (fresh)", Decimal("0.00"), "kirana"),
    (
        "0713",
        "Dried leguminous vegetables (toor/moong/masoor dal, loose)",
        Decimal("0.00"),
        "kirana",
    ),
    ("0803", "Fresh fruits (bananas, apples, citrus)", Decimal("0.00"), "kirana"),
    ("1001", "Wheat and meslin (unbranded/loose)", Decimal("0.00"), "kirana"),
    ("1101", "Wheat or meslin flour (atta, maida)", Decimal("0.00"), "kirana"),
    ("190590", "Bread, chapati, roti, khakhra", Decimal("0.00"), "kirana"),
    ("2501", "Common table salt", Decimal("0.00"), "kirana"),
    ("4820", "School exercise notebooks and registers", Decimal("0.00"), "kirana"),
    ("3002", "Specified life-saving vaccines and antisera", Decimal("0.00"), "medical"),
    # --- 5% Merit Rate (Packaged Food, Personal Care, Medicines, Restaurants) ---
    ("0405", "Butter, ghee, dairy spreads", Decimal("5.00"), "kirana"),
    ("0801", "Coconuts, Brazil nuts, cashew nuts", Decimal("5.00"), "kirana"),
    ("0802", "Almonds, walnuts, pistachios and dry fruits", Decimal("5.00"), "kirana"),
    ("0901", "Coffee (roasted or decaffeinated)", Decimal("5.00"), "kirana"),
    ("0902", "Tea (packaged black/green tea)", Decimal("5.00"), "kirana"),
    ("0910", "Spices (turmeric, chilli, masala blends)", Decimal("5.00"), "kirana"),
    ("1006", "Packaged & labeled rice (Basmati/non-Basmati)", Decimal("5.00"), "kirana"),
    ("1512", "Refined sunflower, groundnut and edible vegetable oils", Decimal("5.00"), "kirana"),
    ("1701", "Cane sugar and jaggery (packaged)", Decimal("5.00"), "kirana"),
    ("1902", "Instant noodles, pasta, vermicelli", Decimal("5.00"), "kirana"),
    ("190531", "Sweet biscuits and cookies", Decimal("5.00"), "kirana"),
    ("2009", "Fruit juices and packaged beverages (non-aerated)", Decimal("5.00"), "kirana"),
    ("2101", "Instant coffee and tea extracts", Decimal("5.00"), "kirana"),
    ("210690", "Namkeen, bhujia, ORS, food preparations", Decimal("5.00"), "kirana"),
    ("3305", "Hair oil and shampoo", Decimal("5.00"), "kirana"),
    ("3306", "Toothpaste, toothpowder and oral care", Decimal("5.00"), "kirana"),
    ("3401", "Bathing soap bars", Decimal("5.00"), "kirana"),
    ("3003", "Medicaments (unbranded / Ayurvedic / bulk formulations)", Decimal("5.00"), "medical"),
    (
        "3004",
        "Allopathic medicines (tablets, capsules, syrups, sprays)",
        Decimal("5.00"),
        "medical",
    ),
    ("3005", "Wadding, gauze, bandages and surgical dressings", Decimal("5.00"), "medical"),
    ("9018", "Medical, surgical, diagnostic instruments", Decimal("5.00"), "medical"),
    ("9025", "Clinical digital thermometers", Decimal("5.00"), "medical"),
    ("9027", "Glucometer test strips and diagnostic kits", Decimal("5.00"), "medical"),
    (
        "996331",
        "Restaurant, café, takeaway and mess food services (no ITC)",
        Decimal("5.00"),
        "restaurant",
    ),
    # --- 18% Standard Rate (Household Chemicals, Packaging, Specified Hotels) ---
    ("3402", "Detergents, dishwash liquid and cleaning agents", Decimal("18.00"), "kirana"),
    ("3923", "Plastic containers and packaging carry-bags", Decimal("18.00"), "general"),
    ("8506", "Primary cells and AA/AAA batteries", Decimal("18.00"), "kirana"),
    (
        "996332",
        "Restaurant service in specified hotel premises (>7500/night)",
        Decimal("18.00"),
        "restaurant",
    ),
    # --- 40% Demerit / Luxury Rate (GST 2.0 Sept 2025) ---
    ("22021010", "Aerated and caffeinated sweetened soft drinks", Decimal("40.00"), "kirana"),
    ("2402", "Cigarettes and tobacco products", Decimal("40.00"), "general"),
]
