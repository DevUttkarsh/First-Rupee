import json
from werkzeug.security import generate_password_hash
from services.validation_service import compute_sha256_bytes


def seed_database(db):
    """Populate initial realistic demo data if the database is empty."""
    existing_users = db.execute("SELECT COUNT(*) FROM users").fetchone()[0]
    if existing_users > 0:
        return

    # 1. Users (Only 'User' and 'Admin' roles)
    users_data = [
        ("Arvind Deshmukh", "admin_fr", "admin@firstrupee.gov.in", generate_password_hash("Admin@2026"), "Admin"),
        ("Priya Sharma", "priya_user", "priya@example.in", generate_password_hash("User@2026"), "User"),
        ("Rohan Verma", "rohan_user", "rohan@example.in", generate_password_hash("User@2026"), "User"),
    ]
    for name, uname, email, pwhash, role in users_data:
        db.execute(
            "INSERT INTO users (full_name, username, email, password_hash, role, is_active, terms_accepted) VALUES (?, ?, ?, ?, ?, 1, 1)",
            (name, uname, email, pwhash, role),
        )

    admin_id = db.execute("SELECT id FROM users WHERE username = 'admin_fr'").fetchone()[0]
    priya_id = db.execute("SELECT id FROM users WHERE username = 'priya_user'").fetchone()[0]

    # 2. Locations (State/UT -> District -> Block/City -> Municipality/Panchayat)
    def add_loc(level, name, parent_id=None, code=None):
        cur = db.execute(
            "INSERT INTO locations (level, name, code, parent_id) VALUES (?, ?, ?, ?)",
            (level, name, code, parent_id),
        )
        return cur.lastrowid

    mh = add_loc("State/UT", "Maharashtra", None, "MH")
    ka = add_loc("State/UT", "Karnataka", None, "KA")
    rj = add_loc("State/UT", "Rajasthan", None, "RJ")
    up = add_loc("State/UT", "Uttar Pradesh", None, "UP")
    tn = add_loc("State/UT", "Tamil Nadu", None, "TN")
    dl = add_loc("State/UT", "National Capital Territory (Demo)", None, "DL")

    pune = add_loc("District", "Pune", mh)
    nagpur = add_loc("District", "Nagpur", mh)
    bengaluru = add_loc("District", "Bengaluru Urban", ka)
    jaipur = add_loc("District", "Jaipur", rj)
    lucknow = add_loc("District", "Lucknow", up)
    chennai = add_loc("District", "Chennai", tn)
    dist_a = add_loc("District", "District A", dl)
    dist_b = add_loc("District", "District B", dl)
    dist_c = add_loc("District", "District C", dl)
    dist_d = add_loc("District", "District D", dl)

    haveli = add_loc("Block/City", "Haveli", pune)
    pune_city = add_loc("Block/City", "Pune City", pune)
    kamptee = add_loc("Block/City", "Kamptee", nagpur)
    yelahanka = add_loc("Block/City", "Yelahanka", bengaluru)
    sanganer = add_loc("Block/City", "Sanganer", jaipur)
    mohanlalganj = add_loc("Block/City", "Mohanlalganj", lucknow)
    adyar = add_loc("Block/City", "Adyar Zone", chennai)

    wagholi = add_loc("Municipality/Panchayat", "Wagholi Gram Panchayat", haveli)
    pmc = add_loc("Municipality/Panchayat", "Pune Municipal Corporation", pune_city)
    kamptee_mc = add_loc("Municipality/Panchayat", "Kamptee Municipal Council", kamptee)
    bbmp_y = add_loc("Municipality/Panchayat", "Yelahanka Ward Committee", yelahanka)
    sanganer_gp = add_loc("Municipality/Panchayat", "Sanganer Panchayat Samiti", sanganer)
    mlg_gp = add_loc("Municipality/Panchayat", "Mohanlalganj Gram Panchayat", mohanlalganj)
    gcc_a = add_loc("Municipality/Panchayat", "Greater Chennai Corp - Adyar", adyar)

    # 3. Departments
    depts = [
        ("Ministry of Rural Development", "MORD", "Rural infrastructure, roads, and livelihood programmes."),
        ("Ministry of Jal Shakti", "MOJS", "Drinking water supply, sanitation, and water conservation."),
        ("Ministry of Housing and Urban Affairs", "MOHUA", "Urban infrastructure, smart cities, and affordable housing."),
        ("Ministry of Education", "MOE", "School infrastructure, digital classrooms, and literacy."),
        ("Ministry of Health and Family Welfare", "MOHFW", "Primary health centres, district hospitals, and public health."),
        ("Sanitation Department", "SAN", "Urban and rural sanitation infrastructure."),
        ("Roads & Highways Department", "ROADS", "District and rural road construction and repair."),
    ]
    dept_ids = {}
    for name, code, desc in depts:
        cur = db.execute("INSERT INTO departments (name, code, description) VALUES (?, ?, ?)", (name, code, desc))
        dept_ids[code] = cur.lastrowid

    # 4. Schemes
    schemes_data = [
        ("Pradhan Mantri Gram Sadak Yojana", "PMGSY", dept_ids["MORD"], 2000, "All-weather rural road connectivity."),
        ("Jal Jeevan Mission", "JJM", dept_ids["MOJS"], 2019, "Functional household tap water connections in rural areas."),
        ("AMRUT 2.0", "AMRUT2", dept_ids["MOHUA"], 2021, "Water-secure cities, sewerage, and urban green spaces."),
        ("Samagra Shiksha Abhiyan", "SSA", dept_ids["MOE"], 2018, "Integrated school infrastructure and quality education."),
        ("National Health Mission", "NHM", dept_ids["MOHFW"], 2013, "Strengthening primary and secondary healthcare facilities."),
        ("Swachh Bharat Mission (District Works)", "SBM", dept_ids["SAN"], 2014, "Community sanitation and waste management."),
        ("District Road Connectivity Programme", "DRCP", dept_ids["ROADS"], 2022, "District-level road repair and culvert works."),
    ]
    scheme_ids = {}
    for name, code, did, yr, obj in schemes_data:
        cur = db.execute(
            "INSERT INTO schemes (name, code, department_id, launch_year, objective, description, is_published) VALUES (?, ?, ?, ?, ?, ?, 1)",
            (name, code, did, yr, obj, obj),
        )
        scheme_ids[code] = cur.lastrowid

    # 5. Data Sources
    sources = [
        ("Union Budget & PFMS Public Portal", "Official Government Portal", "https://pfms.nic.in", "Officially Verified"),
        ("State Treasury Utilization Certificate", "Official Government Document", "UC-2025-MH-04", "Officially Verified"),
        ("User Evidence Submission", "User-Submitted Document", "User-uploaded supporting records", "Pending Verification"),
        ("Admin CSV Batch Import", "Manually Imported Dataset", "Batch Import", "Pending Verification"),
        ("FIRST-RUPEE Hackathon Demo Dataset", "Demo Data", "Internal Demo Seed", "Demo Sample"),
    ]
    src_ids = {}
    for name, stype, ref, vstat in sources:
        cur = db.execute(
            "INSERT INTO data_sources (name, source_type, url_or_reference, verification_status) VALUES (?, ?, ?, ?)",
            (name, stype, ref, vstat),
        )
        src_ids[stype] = cur.lastrowid

    # 6. Projects (12 diverse projects covering Completed, Delayed, In Progress, Planned for ML & exploration)
    projects_seed = [
        ("FR-MH-2024-001", "Wagholi-Kharadi All-Weather Rural Link Road", "PMGSY", "MORD", mh, pune, haveli, wagholi,
         "Construction of 14.5 km bitumen rural road with stormwater drainage.", "Completed", "2023-04-10", "2024-09-30", "2024-09-22", 100.0,
         "Officially Sourced", "Verified", (45000000, 44000000, 44000000, 43250000)),
        ("FR-MH-2024-002", "Kamptee Piped Water Supply Phase II", "JJM", "MOJS", mh, nagpur, kamptee, kamptee_mc,
         "Overhead tank and household tap connections for 4,200 rural households.", "Delayed", "2023-06-01", "2024-12-31", None, 58.0,
         "Officially Sourced", "Verified", (62000000, 60000000, 42000000, 31500000)),
        ("FR-KA-2025-003", "Yelahanka Lake Rejuvenation & Stormwater Drain", "AMRUT2", "MOHUA", ka, bengaluru, yelahanka, bbmp_y,
         "Desilting, bund strengthening, and sewage diversion network.", "In Progress", "2024-07-15", "2026-03-31", None, 64.0,
         "Officially Sourced", "Verified", (85000000, 82000000, 58000000, 49200000)),
        ("FR-RJ-2024-004", "Sanganer Smart Classroom Block Upgrade", "SSA", "MOE", rj, jaipur, sanganer, sanganer_gp,
         "Upgradation of 18 government secondary schools with science labs.", "Completed", "2023-05-01", "2024-08-15", "2024-08-10", 100.0,
         "Officially Sourced", "Verified", (28000000, 27500000, 27500000, 26900000)),
        ("FR-UP-2024-005", "Mohanlalganj Primary Health Centre Expansion", "NHM", "MOHFW", up, lucknow, mohanlalganj, mlg_gp,
         "30-bed maternity wing and diagnostic laboratory block.", "Delayed", "2023-03-12", "2024-10-30", None, 48.0,
         "Officially Sourced", "Verified", (52000000, 50000000, 32000000, 21000000)),
        ("FR-TN-2025-006", "Adyar Urban Water Metering & Loss Reduction", "AMRUT2", "MOHUA", tn, chennai, adyar, gcc_a,
         "Smart bulk flow meters and distribution pipeline replacement.", "In Progress", "2024-09-01", "2026-06-30", None, 52.0,
         "Officially Sourced", "Verified", (74000000, 72000000, 48000000, 39600000)),
        ("FR-MH-2023-007", "Pune City Government School Solar Roofs", "SSA", "MOE", mh, pune, pune_city, pmc,
         "Rooftop solar installation across 24 municipal schools.", "Completed", "2022-11-01", "2023-12-15", "2023-12-01", 100.0,
         "Officially Sourced", "Verified", (19000000, 18500000, 18500000, 18100000)),
        ("FR-KA-2023-008", "Yelahanka Maternal Care Clinic Retrofit", "NHM", "MOHFW", ka, bengaluru, yelahanka, bbmp_y,
         "Equipment modernization and cold-chain vaccine storage.", "Completed", "2022-08-15", "2023-09-30", "2023-09-25", 100.0,
         "Officially Sourced", "Verified", (22000000, 21000000, 21000000, 20400000)),
        ("FR-RJ-2023-009", "Sanganer Rural Overhead Reservoir", "JJM", "MOJS", rj, jaipur, sanganer, sanganer_gp,
         "2.5 Lakh litre overhead reservoir and gravity main.", "Delayed", "2022-10-01", "2024-03-31", None, 62.0,
         "Officially Sourced", "Verified", (36000000, 35000000, 24000000, 17500000)),
        ("FR-UP-2023-010", "Mohanlalganj Village Feeder Road Network", "PMGSY", "MORD", up, lucknow, mohanlalganj, mlg_gp,
         "8.2 km village connectivity road with culvert crossings.", "Completed", "2022-06-01", "2023-11-30", "2023-11-18", 100.0,
         "Officially Sourced", "Verified", (31000000, 30500000, 30500000, 29800000)),
        ("FR-TN-2024-011", "Adyar Community Health & Lab Hub", "NHM", "MOHFW", tn, chennai, adyar, gcc_a,
         "Urban polyclinic and automated pathology hub.", "Delayed", "2023-07-01", "2024-12-01", None, 41.0,
         "Officially Sourced", "Verified", (48000000, 45000000, 26000000, 16200000)),
        ("FR-MH-2026-012", "Haveli Gram Panchayat Greywater Treatment", "JJM", "MOJS", mh, pune, haveli, wagholi,
         "Decentralized greywater stabilization ponds for 3 villages.", "Planned", "2026-01-15", "2027-03-31", None, 15.0,
         "Demo Data", "Demo", (25000000, 24000000, 8000000, 2400000)),
        # Representative records from user-supplied public works & budget dataset
        ("PRJ0037", "Primary Health Centre Upgrade - 037", "JJM", "MOJS", dl, dist_d, None, None,
         "Water supply & sanitation upgrade at District D Primary Health Centre.", "In Progress", "2025-04-27", "2026-08-10", None, 29.0,
         "Manually Imported", "Pending Examination", (9500000, 8987705.77, 8100000, 7948103.65)),
        ("PRJ0117", "Primary Health Centre Upgrade - 117", "DRCP", "ROADS", dl, dist_d, None, None,
         "Approach road and PHC infrastructure upgrade in District D.", "Delayed", "2024-10-28", "2027-04-24", None, 85.0,
         "Manually Imported", "Pending Examination", (14235030.87, 14296627.72, 8580986.69, 10011628.69)),
        ("PRJ0153", "School Renovation - 153", "SSA", "MOE", dl, dist_c, None, None,
         "School building renovation and classroom expansion in District C.", "In Progress", "2025-10-27", "2026-09-01", None, 25.0,
         "Manually Imported", "Pending Examination", (1675416.93, 1675416.93, 1547774.71, 1987407.47)),
    ]

    proj_ids = {}
    for (pcode, pname, scode, dcode, st_id, dt_id, bc_id, lb_id, desc, status, sdate, edate, adate, prog, origin, vstat, fins) in projects_seed:
        ds_id = src_ids["Demo Data"] if origin == "Demo Data" else src_ids["Official Government Portal"]
        cur = db.execute(
            """INSERT INTO projects (
               project_code, name, scheme_id, department_id, state_id, district_id, block_city_id, local_body_id,
               description, status, start_date, expected_completion_date, actual_completion_date, progress_percent,
               data_source_id, record_origin, verification_status, is_published, created_by
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?)""",
            (pcode, pname, scheme_ids[scode], dept_ids[dcode], st_id, dt_id, bc_id, lb_id,
             desc, status, sdate, edate, adate, prog, ds_id, origin, vstat, admin_id),
        )
        pid = cur.lastrowid
        proj_ids[pcode] = pid

        alloc, sanc, rel, exp = fins
        unspent = round(rel - exp, 2)
        fy = "2025-26" if "2025" in pcode or "2026" in pcode else ("2024-25" if "2024" in pcode else "2023-24")
        db.execute(
            """INSERT INTO financial_records (
               project_id, scheme_id, department_id, state_id, financial_year, reporting_period,
               allocated_amount, sanctioned_amount, released_amount, expenditure_amount,
               unspent_balance, unspent_calculable, data_source_id, source_reference,
               record_origin, verification_status, is_published
            ) VALUES (?, ?, ?, ?, ?, 'Annual (Apr-Mar)', ?, ?, ?, ?, ?, 1, ?, ?, ?, ?, 1)""",
            (pid, scheme_ids[scode], dept_ids[dcode], st_id, fy, alloc, sanc, rel, exp, unspent,
             ds_id, f"PFMS-{pcode}", origin, "Demo" if origin == "Demo Data" else "Verified"),
        )

        db.execute(
            """INSERT INTO project_progress (project_id, milestone_title, progress_percent, notes, recorded_date, recorded_by)
               VALUES (?, ?, ?, ?, ?, ?)""",
            (pid, f"Status recorded: {status}", prog, f"Progress verified at {prog}%.", sdate, admin_id),
        )

    # Add historical multi-year aggregate records for 2022-23 so OLS Linear Regression has >= 3 distinct years
    db.execute(
        """INSERT INTO financial_records (
           project_id, scheme_id, department_id, state_id, financial_year, reporting_period,
           allocated_amount, sanctioned_amount, released_amount, expenditure_amount,
           unspent_balance, unspent_calculable, data_source_id, source_reference,
           record_origin, verification_status, is_published
        ) VALUES (?, ?, ?, ?, '2022-23', 'Annual (Apr-Mar)', 30000000, 29000000, 25000000, 20500000, 4500000, 1, ?, 'PFMS-HIST-2022', 'Officially Sourced', 'Verified', 1)""",
        (proj_ids["FR-MH-2023-007"], scheme_ids["SSA"], dept_ids["MOE"], mh, src_ids["Official Government Portal"]),
    )

    # 7. Sample User Submission (Pending Admin Review + ML Alert demonstration)
    cur_sub = db.execute(
        """INSERT INTO submissions (
           user_id, project_code, project_name, scheme_id, department_id, state_id, district_id,
           block_city_id, local_body_id, project_status, start_date, expected_completion_date,
           description, financial_year, reporting_period,
           allocated_amount, sanctioned_amount, released_amount, expenditure_amount, unspent_balance,
           source_reference, status
        ) VALUES (?, 'FR-MH-2025-099', 'Wagholi Solar Streetlight Phase I', ?, ?, ?, ?, ?, ?,
                  'In Progress', '2025-02-01', '2026-02-28',
                  'Installation of 180 LED solar streetlights along Gram Panchayat roads.',
                  '2025-26', 'Q1-Q3 (Apr-Dec)', 12000000, 11500000, 8000000, 8650000, 0,
                  'Gram Panchayat Work Order #WP-2025-18', 'Submitted')""",
        (priya_id, scheme_ids["PMGSY"], dept_ids["MORD"], mh, pune, haveli, wagholi),
    )
    sub_id = cur_sub.lastrowid

    db.execute(
        """INSERT INTO ml_alerts (
           target_type, target_id, algorithm, anomaly_category, severity,
           detection_reason, supporting_values, input_summary, limitations
        ) VALUES (
           'submission', ?, 'Financial Ratio Rule + Statistical Check',
           'Expenditure Exceeds Released Funds', 'High',
           'Reported expenditure (₹86,50,000) exceeds released funds (₹80,00,000) for Q1-Q3 (Apr-Dec). Indicates further examination is needed — not proof of wrongdoing.',
           ?, 'Released=₹80,00,000, Expenditure=₹86,50,000',
           'May reflect unrecorded prior-period carry-forward or pending release tranche.'
        )""",
        (sub_id, json.dumps({"released": 8000000, "expenditure": 8650000, "ratio": 1.081})),
    )

    # Additional ML alerts derived from imported dataset patterns (PRJ0037, PRJ0117, PRJ0153)
    db.execute(
        """INSERT INTO ml_alerts (
           target_type, target_id, algorithm, anomaly_category, severity,
           detection_reason, supporting_values, input_summary, limitations
        ) VALUES
        ('project', ?, 'Custom Isolation Forest + Progress-Spend Ratio',
         'High Spending Compared With Reported Progress', 'Medium',
         'PRJ0037 reports 88.4% of sanctioned funds spent (₹79,48,103.65 / ₹89,87,705.77) while physical completion is 29%. Flagged for examination — not proof of wrongdoing.',
         ?, 'Completion=29%, Spent=₹79,48,103.65, Sanctioned=₹89,87,705.77',
         'Upfront material/equipment procurement can cause spending to lead physical completion percentage.'),
        ('financial_record', ?, 'Financial Rule + Z-Score Check',
         'Expenditure Exceeds Released Funds', 'High',
         'BUD0016 (PRJ0117): Actual expenditure (₹1,00,11,628.69) exceeds released funds (₹85,80,986.69), resulting in negative remaining balance (-₹14,30,642.00).',
         ?, 'Released=₹85,80,986.69, Expenditure=₹1,00,11,628.69',
         'Requires verification of pending tranche releases or unrecorded adjustments.')""",
        (
            proj_ids["PRJ0037"],
            json.dumps({"completion_pct": 29.0, "spent": 7948103.65, "sanctioned": 8987705.77}),
            proj_ids["PRJ0117"],
            json.dumps({"released": 8580986.69, "expenditure": 10011628.69, "remaining": -1430642.0}),
        ),
    )

    # 8. Announcements & Feedback
    db.execute(
        """INSERT INTO announcements (title, content, published_by) VALUES
           ('FY 2025-26 Q3 Public Financial Records Published',
            'Verified fund allocation, sanction, release, and expenditure statements for 12 public projects are now live for inspection.', ?),
           ('6-Layer Verification & Custom ML Transparency Policy',
            'All User-submitted records undergo SHA-256 integrity hashing, structural & financial rule checks, and statistical anomaly screening prior to Admin review.', ?)""",
        (admin_id, admin_id),
    )

    db.execute(
        """INSERT INTO feedback (user_id, category, project_id, description, status) VALUES
           (?, 'Missing Information Report', ?, 'Please attach the Q4 utilization certificate for Kamptee Piped Water Supply Phase II.', 'Open')""",
        (priya_id, proj_ids["FR-MH-2024-002"]),
    )

    db.execute(
        """INSERT INTO audit_logs (account_id, account_username, account_role, event_type, target_type, target_id, details)
           VALUES (?, 'admin_fr', 'Admin', 'SYSTEM_SEEDED', 'system', NULL, 'Initial demo dataset and accounts seeded.')""",
        (admin_id,),
    )
    db.commit()
