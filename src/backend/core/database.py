"""
university_database.py (v4 — expanded, data-only)
------------------------------------------------------
PURE DATA module for the Study Abroad AI Agent. No logic lives here —
models.py turns this seed data into full UniversityProfile objects.

WHAT CHANGED IN v4:
  * ~237 real institutions across the same top-10 destinations (was ~172),
    now including private universities, business schools, universities of
    applied sciences, colleges/polytechnics and technological universities.
  * Fixed factually wrong cities from v3 (Princeton was "New York",
    Yale "Boston", Caltech "Los Angeles", Oxford "London", etc.).
  * Each institution now carries: institution type, approximate QS rank
    (or None if unranked), a course-scope tag, and a co-op/internship flag.
  * Course catalog expanded from 9 to 14 courses with categories, so every
    popular course (incl. MBA) is offered by every comprehensive university
    — e.g. Ireland + MBA now returns 13 institutions instead of 1.
  * COUNTRY_PROFILE expanded: living costs, typical intakes, deadline
    windows, and a graduate-salary baseline per country.
  * COUNTRY_CITIES is auto-synced with the seed at import time, so the city
    dropdown always contains every city that actually appears in the DB.

HONESTY NOTE (unchanged policy from v3): institution names, cities, URLs,
types and approximate QS bands are real/curated. Tuition, IELTS cutoffs,
placement, acceptance rates, populations and salaries are ILLUSTRATIVE,
deterministically synthesized in models.py — always verify on the official
site before applying. Reaching fully-verified live data at 1000+ scale
needs a scraping pipeline or a paid education-data API (see app.py notes).
"""

TOP10_COUNTRIES = [
    "USA", "Canada", "United Kingdom", "Australia", "Germany",
    "Ireland", "New Zealand", "France", "Netherlands", "Singapore", "Italy",
]

# ---------------------------------------------------------------------------
# COURSE CATALOG — course -> category. Categories drive "related course"
# matching in the recommendation engine and which scopes offer the course.
# ---------------------------------------------------------------------------

COURSE_CATALOG = {
    "Computer Science": "Computing & IT",
    "Data Science": "Computing & IT",
    "Artificial Intelligence": "Computing & IT",
    "Cybersecurity": "Computing & IT",
    "Information Technology": "Computing & IT",
    "Software Engineering": "Computing & IT",
    "Computer Engineering": "Engineering",
    "Electrical Engineering": "Engineering",
    "Mechanical Engineering": "Engineering",
    "Civil Engineering": "Engineering",
    "MBA": "Business & Management",
    "Business Analytics": "Business & Management",
    "Finance": "Business & Management",
    "International Business": "Business & Management",
    # v21 expansion — offered by comprehensive RESEARCH universities only
    # (colleges, polytechnics, business schools and applied-science
    # institutions don't get these; see _courses_for in models.py).
    "Psychology": "Social Sciences & Education",
    "International Relations": "Social Sciences & Education",
    "Education": "Social Sciences & Education",
    "Biotechnology": "Natural & Life Sciences",
    "Environmental Science": "Natural & Life Sciences",
    "Mathematics": "Natural & Life Sciences",
    "Physics": "Natural & Life Sciences",
    "Chemistry": "Natural & Life Sciences",
    "Biology": "Natural & Life Sciences",
    "Journalism & Media": "Media & Design",
    "Digital Media & Design": "Media & Design",
    "Public Health": "Health Sciences",
}

COMPUTING_COURSES = [c for c, cat in COURSE_CATALOG.items() if cat == "Computing & IT"]
ENGINEERING_COURSES = [c for c, cat in COURSE_CATALOG.items() if cat == "Engineering"]
BUSINESS_COURSES = [c for c, cat in COURSE_CATALOG.items() if cat == "Business & Management"]
ACADEMIC_COURSES = [c for c, cat in COURSE_CATALOG.items()
                    if cat in ("Social Sciences & Education", "Natural & Life Sciences",
                               "Media & Design", "Health Sciences")]

# Categories only comprehensive research universities offer.
RESEARCH_ONLY_CATEGORIES = {"Social Sciences & Education", "Natural & Life Sciences",
                            "Media & Design", "Health Sciences"}

# Scope tag -> which courses an institution offers.
#   ALL  = comprehensive university (plus academic disciplines at research unis)
#   TECH = technology-focused (computing + engineering, no MBA/business)
#   BIZ  = business school (business courses only, Master's-level focus)
SCOPE_COURSES = {
    "ALL": COMPUTING_COURSES + ENGINEERING_COURSES + BUSINESS_COURSES + ACADEMIC_COURSES,
    "TECH": COMPUTING_COURSES + ENGINEERING_COURSES,
    "BIZ": BUSINESS_COURSES,
}

# ---------------------------------------------------------------------------
# COUNTRY PROFILES — per-country baselines used by the synthesizer.
#   tuition_usd  : typical Master's tuition/year at a public university
#   duration     : typical Master's duration (years)
#   ielts_base   : typical minimum IELTS band
#   living_usd   : typical living cost/year (non-premium city)
#   salary_usd   : typical graduate starting salary baseline
#   intakes      : typical intake windows
#   deadlines    : human-readable application-deadline guidance
# ---------------------------------------------------------------------------

COUNTRY_PROFILE = {
    "USA":            {"tuition_usd": 46000, "duration": 2.0, "ielts_base": 6.5, "living_usd": 18000, "salary_usd": 82000,
                       "intakes": ["Fall (Aug/Sep)", "Spring (Jan)"],
                       "deadlines": "Fall: Dec–Mar · Spring: Sep–Oct (varies by program)"},
    "United Kingdom": {"tuition_usd": 30000, "duration": 1.0, "ielts_base": 6.5, "living_usd": 15500, "salary_usd": 45000,
                       "intakes": ["September", "January (many programs)"],
                       "deadlines": "Sep intake: rolling, apply by Jun · Jan intake: apply by Oct"},
    "Canada":         {"tuition_usd": 18000, "duration": 2.0, "ielts_base": 6.5, "living_usd": 13000, "salary_usd": 55000,
                       "intakes": ["Fall (Sep)", "Winter (Jan)", "Summer (May, limited)"],
                       "deadlines": "Fall: Jan–Mar · Winter: Sep–Oct (colleges often rolling)"},
    "Australia":      {"tuition_usd": 30000, "duration": 2.0, "ielts_base": 6.5, "living_usd": 15000, "salary_usd": 52000,
                       "intakes": ["February", "July"],
                       "deadlines": "Feb intake: Oct–Dec · Jul intake: Apr–May"},
    "Germany":        {"tuition_usd": 2500,  "duration": 2.0, "ielts_base": 6.0, "living_usd": 12000, "salary_usd": 58000,
                       "intakes": ["Winter (Oct)", "Summer (Apr, limited)"],
                       "deadlines": "Winter (Oct): apply by Jul 15 · Summer (Apr): apply by Jan 15"},
    "Ireland":        {"tuition_usd": 23000, "duration": 1.0, "ielts_base": 6.5, "living_usd": 14000, "salary_usd": 48000,
                       "intakes": ["September", "January (limited)"],
                       "deadlines": "Sep intake: rolling, apply by Jun 30"},
    "New Zealand":    {"tuition_usd": 27000, "duration": 2.0, "ielts_base": 6.5, "living_usd": 13500, "salary_usd": 46000,
                       "intakes": ["February", "July"],
                       "deadlines": "Feb: apply by Dec 1 · Jul: apply by May 1"},
    "France":         {"tuition_usd": 12000, "duration": 2.0, "ielts_base": 6.5, "living_usd": 13000, "salary_usd": 47000,
                       "intakes": ["September", "January (limited)"],
                       "deadlines": "Sep intake: Jan–Apr (Campus France timelines apply)"},
    "Netherlands":    {"tuition_usd": 16000, "duration": 1.0, "ielts_base": 6.5, "living_usd": 14000, "salary_usd": 50000,
                       "intakes": ["September", "February (limited)"],
                       "deadlines": "Sep: apply by May 1 (selective programs: Jan 15) · Feb: by Oct 15"},
    "Italy":          {"tuition_usd": 3500,  "duration": 2.0, "ielts_base": 6.0, "living_usd": 12000, "salary_usd": 40000,
                       "intakes": ["September"],
                       "deadlines": "Sep intake: university calls vary, often Nov-Mar (confirm programme call)"},
    "Singapore":      {"tuition_usd": 29000, "duration": 1.5, "ielts_base": 6.5, "living_usd": 16000, "salary_usd": 60000,
                       "intakes": ["August", "January (limited)"],
                       "deadlines": "Aug intake: Jan–Mar · Jan intake: Jul–Sep"},
}

# ---------------------------------------------------------------------------
# COUNTRY META — visa friendliness, post-study work rights, safety and
# quality of life (illustrative 1–5 scales; verify current immigration rules
# on official government sites). Used by the ranking engine's
# "Visa & Life" pillar and shown on country-level UI hints.
# ---------------------------------------------------------------------------

COUNTRY_META = {
    "USA":            {"visa": 3.0, "psw_years": 1.0, "psw_note": "F-1 OPT 12 months (+24-month STEM extension)", "safety": 3.4, "qol": 4.2},
    "Canada":         {"visa": 4.8, "psw_years": 3.0, "psw_note": "PGWP post-study work permit up to 3 years",    "safety": 4.4, "qol": 4.5},
    "United Kingdom": {"visa": 4.2, "psw_years": 2.0, "psw_note": "Graduate Route: 2 years (3 for PhD)",          "safety": 4.0, "qol": 4.2},
    "Australia":      {"visa": 4.4, "psw_years": 3.0, "psw_note": "Temporary Graduate visa 2–4 years",            "safety": 4.3, "qol": 4.6},
    "Germany":        {"visa": 4.0, "psw_years": 1.5, "psw_note": "18-month job-seeker residence permit",         "safety": 4.2, "qol": 4.4},
    "Ireland":        {"visa": 4.5, "psw_years": 2.0, "psw_note": "Third Level Graduate Programme: up to 2 years","safety": 4.3, "qol": 4.3},
    "New Zealand":    {"visa": 4.3, "psw_years": 3.0, "psw_note": "Post-study work visa up to 3 years",           "safety": 4.5, "qol": 4.6},
    "France":         {"visa": 3.6, "psw_years": 1.0, "psw_note": "APS job-search stay 12–24 months",             "safety": 3.8, "qol": 4.3},
    "Netherlands":    {"visa": 4.1, "psw_years": 1.0, "psw_note": "Orientation Year permit (12 months)",          "safety": 4.4, "qol": 4.6},
    "Italy":          {"visa": 3.6, "psw_years": 1.0, "psw_note": "Job-search residence options after graduation; verify current rules", "safety": 3.8, "qol": 4.2},
    "Singapore":      {"visa": 3.2, "psw_years": 1.0, "psw_note": "Work passes tied to a job offer after graduation", "safety": 4.9, "qol": 4.4},
}

# Cities where living costs run notably above the country baseline.
HIGH_COST_CITIES = {
    "New York", "San Francisco", "Boston", "Los Angeles", "Seattle", "San Jose", "Hoboken",
    "London", "Oxford", "Cambridge", "Edinburgh",
    "Toronto", "Vancouver",
    "Sydney", "Melbourne",
    "Munich", "Frankfurt", "Hamburg",
    "Dublin",
    "Auckland",
    "Paris",
    "Amsterdam", "Utrecht", "The Hague",
    "Singapore",
}

# ---------------------------------------------------------------------------
# INSTITUTION SEED
# (name, country, city, official_url, institution_type, approx_qs_rank_or_None,
#  scope, coop_or_strong_internship_program)
#
# QS ranks are APPROXIMATE recent bands for illustration, not live data.
# ---------------------------------------------------------------------------

UNIVERSITY_SEED = [
    # ---- USA (48 core + 30 expansion) ----
    ("Massachusetts Institute of Technology", "USA", "Cambridge", "https://www.mit.edu", "Private Research University", 1, "ALL", False),
    ("Stanford University", "USA", "Stanford", "https://www.stanford.edu", "Private Research University", 6, "ALL", False),
    ("Carnegie Mellon University", "USA", "Pittsburgh", "https://www.cmu.edu", "Private Research University", 58, "ALL", False),
    ("University of California, Berkeley", "USA", "Berkeley", "https://www.berkeley.edu", "Public Research University", 12, "ALL", False),
    ("Arizona State University", "USA", "Tempe", "https://www.asu.edu", "Public Research University", 179, "ALL", False),
    ("Northeastern University", "USA", "Boston", "https://www.northeastern.edu", "Private Research University", 375, "ALL", True),
    ("University at Buffalo (SUNY)", "USA", "Buffalo", "https://www.buffalo.edu", "Public Research University", 348, "ALL", False),
    ("Purdue University", "USA", "West Lafayette", "https://www.purdue.edu", "Public Research University", 89, "ALL", True),
    ("University of Texas at Austin", "USA", "Austin", "https://www.utexas.edu", "Public Research University", 66, "ALL", False),
    ("Ohio State University", "USA", "Columbus", "https://www.osu.edu", "Public Research University", 171, "ALL", False),
    ("Illinois Institute of Technology", "USA", "Chicago", "https://www.iit.edu", "Private Research University", 437, "ALL", True),
    ("University of Illinois Urbana-Champaign", "USA", "Champaign", "https://www.illinois.edu", "Public Research University", 69, "ALL", False),
    ("Georgia Institute of Technology", "USA", "Atlanta", "https://www.gatech.edu", "Public Research University", 62, "ALL", True),
    ("University of Washington", "USA", "Seattle", "https://www.washington.edu", "Public Research University", 76, "ALL", False),
    ("University of Michigan", "USA", "Ann Arbor", "https://www.umich.edu", "Public Research University", 44, "ALL", False),
    ("New York University", "USA", "New York", "https://www.nyu.edu", "Private Research University", 43, "ALL", False),
    ("University of California, Los Angeles", "USA", "Los Angeles", "https://www.ucla.edu", "Public Research University", 42, "ALL", False),
    ("University of California, San Diego", "USA", "San Diego", "https://www.ucsd.edu", "Public Research University", 63, "ALL", False),
    ("University of Wisconsin-Madison", "USA", "Madison", "https://www.wisc.edu", "Public Research University", 102, "ALL", False),
    ("Harvard University", "USA", "Cambridge", "https://www.harvard.edu", "Private Research University", 4, "ALL", False),
    ("Princeton University", "USA", "Princeton", "https://www.princeton.edu", "Private Research University", 22, "TECH", False),
    ("Yale University", "USA", "New Haven", "https://www.yale.edu", "Private Research University", 23, "ALL", False),
    ("Columbia University", "USA", "New York", "https://www.columbia.edu", "Private Research University", 34, "ALL", False),
    ("University of Pennsylvania", "USA", "Philadelphia", "https://www.upenn.edu", "Private Research University", 11, "ALL", False),
    ("Cornell University", "USA", "Ithaca", "https://www.cornell.edu", "Private Research University", 16, "ALL", False),
    ("California Institute of Technology", "USA", "Pasadena", "https://www.caltech.edu", "Private Research University", 10, "TECH", False),
    ("University of Chicago", "USA", "Chicago", "https://www.uchicago.edu", "Private Research University", 21, "ALL", False),
    ("Duke University", "USA", "Durham", "https://www.duke.edu", "Private Research University", 61, "ALL", False),
    ("Johns Hopkins University", "USA", "Baltimore", "https://www.jhu.edu", "Private Research University", 32, "ALL", False),
    ("Northwestern University", "USA", "Chicago", "https://www.northwestern.edu", "Private Research University", 50, "ALL", False),
    ("Rice University", "USA", "Houston", "https://www.rice.edu", "Private Research University", 141, "ALL", False),
    ("University of Southern California", "USA", "Los Angeles", "https://www.usc.edu", "Private Research University", 125, "ALL", False),
    ("University of North Carolina at Chapel Hill", "USA", "Chapel Hill", "https://www.unc.edu", "Public Research University", 145, "ALL", False),
    ("University of Virginia", "USA", "Charlottesville", "https://www.virginia.edu", "Public Research University", 213, "ALL", False),
    ("Texas A&M University", "USA", "College Station", "https://www.tamu.edu", "Public Research University", 154, "ALL", False),
    ("Pennsylvania State University", "USA", "University Park", "https://www.psu.edu", "Public Research University", 105, "ALL", False),
    ("University of Florida", "USA", "Gainesville", "https://www.ufl.edu", "Public Research University", 161, "ALL", False),
    ("Boston University", "USA", "Boston", "https://www.bu.edu", "Private Research University", 108, "ALL", False),
    ("Indiana University Bloomington", "USA", "Bloomington", "https://www.indiana.edu", "Public Research University", 355, "ALL", False),
    ("Rutgers University-New Brunswick", "USA", "New Brunswick", "https://www.rutgers.edu", "Public Research University", 322, "ALL", False),
    ("University of Massachusetts Amherst", "USA", "Amherst", "https://www.umass.edu", "Public Research University", 350, "ALL", False),
    ("Stevens Institute of Technology", "USA", "Hoboken", "https://www.stevens.edu", "Private Research University", 620, "ALL", True),
    ("San Jose State University", "USA", "San Jose", "https://www.sjsu.edu", "Public University", None, "ALL", True),
    ("University of Colorado Boulder", "USA", "Boulder", "https://www.colorado.edu", "Public Research University", 176, "ALL", False),
    ("University of Minnesota Twin Cities", "USA", "Minneapolis", "https://www.umn.edu", "Public Research University", 138, "ALL", False),
    ("Rochester Institute of Technology", "USA", "Rochester", "https://www.rit.edu", "Private University", 660, "ALL", True),
    ("Babson College", "USA", "Boston", "https://www.babson.edu", "Business School", None, "BIZ", False),
    ("Hult International Business School", "USA", "Boston", "https://www.hult.edu", "Business School", None, "BIZ", False),

    # ---- United Kingdom (45) ----
    ("University of Oxford", "United Kingdom", "Oxford", "https://www.ox.ac.uk", "Public Research University", 3, "ALL", False),
    ("University of Cambridge", "United Kingdom", "Cambridge", "https://www.cam.ac.uk", "Public Research University", 5, "ALL", False),
    ("Imperial College London", "United Kingdom", "London", "https://www.imperial.ac.uk", "Public Research University", 2, "ALL", False),
    ("UCL (University College London)", "United Kingdom", "London", "https://www.ucl.ac.uk", "Public Research University", 9, "ALL", False),
    ("London School of Economics", "United Kingdom", "London", "https://www.lse.ac.uk", "Public Research University", 50, "BIZ", False),
    ("London Business School", "United Kingdom", "London", "https://www.london.edu", "Business School", None, "BIZ", False),
    ("University of Manchester", "United Kingdom", "Manchester", "https://www.manchester.ac.uk", "Public Research University", 34, "ALL", False),
    ("University of Edinburgh", "United Kingdom", "Edinburgh", "https://www.ed.ac.uk", "Public Research University", 27, "ALL", False),
    ("King's College London", "United Kingdom", "London", "https://www.kcl.ac.uk", "Public Research University", 40, "ALL", False),
    ("University of Warwick", "United Kingdom", "Coventry", "https://www.warwick.ac.uk", "Public Research University", 69, "ALL", False),
    ("University of Bristol", "United Kingdom", "Bristol", "https://www.bristol.ac.uk", "Public Research University", 54, "ALL", False),
    ("University of Leeds", "United Kingdom", "Leeds", "https://www.leeds.ac.uk", "Public Research University", 82, "ALL", False),
    ("University of Glasgow", "United Kingdom", "Glasgow", "https://www.gla.ac.uk", "Public Research University", 78, "ALL", False),
    ("University of Sheffield", "United Kingdom", "Sheffield", "https://www.sheffield.ac.uk", "Public Research University", 105, "ALL", False),
    ("University of Southampton", "United Kingdom", "Southampton", "https://www.southampton.ac.uk", "Public Research University", 80, "ALL", False),
    ("Queen's University Belfast", "United Kingdom", "Belfast", "https://www.qub.ac.uk", "Public Research University", 202, "ALL", False),
    ("University of Nottingham", "United Kingdom", "Nottingham", "https://www.nottingham.ac.uk", "Public Research University", 108, "ALL", False),
    ("Newcastle University", "United Kingdom", "Newcastle", "https://www.ncl.ac.uk", "Public Research University", 129, "ALL", False),
    ("University of York", "United Kingdom", "York", "https://www.york.ac.uk", "Public Research University", 167, "ALL", False),
    ("Loughborough University", "United Kingdom", "Loughborough", "https://www.lboro.ac.uk", "Public Research University", 212, "ALL", True),
    ("Durham University", "United Kingdom", "Durham", "https://www.durham.ac.uk", "Public Research University", 89, "ALL", False),
    ("University of Birmingham", "United Kingdom", "Birmingham", "https://www.birmingham.ac.uk", "Public Research University", 76, "ALL", False),
    ("University of St Andrews", "United Kingdom", "St Andrews", "https://www.st-andrews.ac.uk", "Public Research University", 104, "ALL", False),
    ("University of Exeter", "United Kingdom", "Exeter", "https://www.exeter.ac.uk", "Public Research University", 155, "ALL", False),
    ("University of Bath", "United Kingdom", "Bath", "https://www.bath.ac.uk", "Public Research University", 150, "ALL", True),
    ("Cardiff University", "United Kingdom", "Cardiff", "https://www.cardiff.ac.uk", "Public Research University", 186, "ALL", False),
    ("Lancaster University", "United Kingdom", "Lancaster", "https://www.lancaster.ac.uk", "Public Research University", 141, "ALL", False),
    ("University of Leicester", "United Kingdom", "Leicester", "https://www.le.ac.uk", "Public Research University", 285, "ALL", False),
    ("University of Liverpool", "United Kingdom", "Liverpool", "https://www.liverpool.ac.uk", "Public Research University", 165, "ALL", False),
    ("University of Surrey", "United Kingdom", "Guildford", "https://www.surrey.ac.uk", "Public Research University", 285, "ALL", True),
    ("University of Sussex", "United Kingdom", "Brighton", "https://www.sussex.ac.uk", "Public Research University", 246, "ALL", False),
    ("University of Aberdeen", "United Kingdom", "Aberdeen", "https://www.abdn.ac.uk", "Public Research University", 236, "ALL", False),
    ("University of Dundee", "United Kingdom", "Dundee", "https://www.dundee.ac.uk", "Public Research University", 418, "ALL", False),
    ("University of Strathclyde", "United Kingdom", "Glasgow", "https://www.strath.ac.uk", "Public Research University", 281, "ALL", False),
    ("Heriot-Watt University", "United Kingdom", "Edinburgh", "https://www.hw.ac.uk", "Public Research University", 235, "ALL", False),
    ("University of Reading", "United Kingdom", "Reading", "https://www.reading.ac.uk", "Public Research University", 169, "ALL", False),
    ("Queen Mary University of London", "United Kingdom", "London", "https://www.qmul.ac.uk", "Public Research University", 120, "ALL", False),
    ("City, University of London", "United Kingdom", "London", "https://www.city.ac.uk", "Public University", 352, "ALL", False),
    ("Cranfield University", "United Kingdom", "Cranfield", "https://www.cranfield.ac.uk", "Public Research University", None, "ALL", True),
    ("Aston University", "United Kingdom", "Birmingham", "https://www.aston.ac.uk", "Public University", 423, "ALL", True),
    ("Coventry University", "United Kingdom", "Coventry", "https://www.coventry.ac.uk", "Public University", 526, "ALL", False),
    ("University of Greenwich", "United Kingdom", "London", "https://www.gre.ac.uk", "Public University", 671, "ALL", False),
    ("Manchester Metropolitan University", "United Kingdom", "Manchester", "https://www.mmu.ac.uk", "Public University", 590, "ALL", False),
    ("Nottingham Trent University", "United Kingdom", "Nottingham", "https://www.ntu.ac.uk", "Public University", 595, "ALL", False),
    ("Birmingham City University", "United Kingdom", "Birmingham", "https://www.bcu.ac.uk", "Public University", None, "ALL", False),

    # ---- Canada (31) ----
    ("University of Toronto", "Canada", "Toronto", "https://www.utoronto.ca", "Public Research University", 25, "ALL", True),
    ("University of British Columbia", "Canada", "Vancouver", "https://www.ubc.ca", "Public Research University", 38, "ALL", True),
    ("McGill University", "Canada", "Montreal", "https://www.mcgill.ca", "Public Research University", 29, "ALL", False),
    ("University of Waterloo", "Canada", "Waterloo", "https://www.uwaterloo.ca", "Public Research University", 115, "ALL", True),
    ("Simon Fraser University", "Canada", "Burnaby", "https://www.sfu.ca", "Public Research University", 298, "ALL", True),
    ("University of Calgary", "Canada", "Calgary", "https://www.ucalgary.ca", "Public Research University", 198, "ALL", True),
    ("University of Alberta", "Canada", "Edmonton", "https://www.ualberta.ca", "Public Research University", 96, "ALL", True),
    ("University of Ottawa", "Canada", "Ottawa", "https://www.uottawa.ca", "Public Research University", 189, "ALL", True),
    ("Conestoga College", "Canada", "Kitchener", "https://www.conestogac.on.ca", "Public College / Polytechnic", None, "ALL", True),
    ("Seneca Polytechnic", "Canada", "Toronto", "https://www.senecapolytechnic.ca", "Public College / Polytechnic", None, "ALL", True),
    ("Humber College", "Canada", "Toronto", "https://www.humber.ca", "Public College / Polytechnic", None, "ALL", True),
    ("George Brown College", "Canada", "Toronto", "https://www.georgebrown.ca", "Public College / Polytechnic", None, "ALL", True),
    ("York University", "Canada", "Toronto", "https://www.yorku.ca", "Public Research University", 362, "ALL", True),
    ("Concordia University", "Canada", "Montreal", "https://www.concordia.ca", "Public Research University", 387, "ALL", True),
    ("Carleton University", "Canada", "Ottawa", "https://www.carleton.ca", "Public Research University", 601, "ALL", True),
    ("Western University", "Canada", "London (ON)", "https://www.uwo.ca", "Public Research University", 120, "ALL", False),
    ("Queen's University", "Canada", "Kingston", "https://www.queensu.ca", "Public Research University", 193, "ALL", False),
    ("McMaster University", "Canada", "Hamilton (ON)", "https://www.mcmaster.ca", "Public Research University", 176, "ALL", True),
    ("Dalhousie University", "Canada", "Halifax", "https://www.dal.ca", "Public Research University", 298, "ALL", True),
    ("University of Victoria", "Canada", "Victoria", "https://www.uvic.ca", "Public Research University", 334, "ALL", True),
    ("University of Manitoba", "Canada", "Winnipeg", "https://www.umanitoba.ca", "Public Research University", 677, "ALL", True),
    ("University of Saskatchewan", "Canada", "Saskatoon", "https://www.usask.ca", "Public Research University", 345, "ALL", False),
    ("University of Windsor", "Canada", "Windsor", "https://www.uwindsor.ca", "Public Research University", 547, "ALL", True),
    ("University of Guelph", "Canada", "Guelph", "https://www.uoguelph.ca", "Public Research University", 486, "ALL", True),
    ("Université Laval", "Canada", "Quebec City", "https://www.ulaval.ca", "Public Research University", 433, "ALL", False),
    ("Toronto Metropolitan University", "Canada", "Toronto", "https://www.torontomu.ca", "Public University", 850, "ALL", True),
    ("University of New Brunswick", "Canada", "Fredericton", "https://www.unb.ca", "Public University", None, "ALL", True),
    ("Memorial University of Newfoundland", "Canada", "St. John's", "https://www.mun.ca", "Public University", 651, "ALL", True),
    ("Brock University", "Canada", "St. Catharines", "https://www.brocku.ca", "Public University", None, "ALL", True),
    ("Fanshawe College", "Canada", "London (ON)", "https://www.fanshawec.ca", "Public College / Polytechnic", None, "ALL", True),
    ("British Columbia Institute of Technology", "Canada", "Burnaby", "https://www.bcit.ca", "Public College / Polytechnic", None, "ALL", True),

    # ---- Australia (27) ----
    ("University of Melbourne", "Australia", "Melbourne", "https://www.unimelb.edu.au", "Public Research University", 13, "ALL", False),
    ("University of Sydney", "Australia", "Sydney", "https://www.sydney.edu.au", "Public Research University", 18, "ALL", False),
    ("University of New South Wales", "Australia", "Sydney", "https://www.unsw.edu.au", "Public Research University", 19, "ALL", True),
    ("Monash University", "Australia", "Melbourne", "https://www.monash.edu", "Public Research University", 37, "ALL", False),
    ("Australian National University", "Australia", "Canberra", "https://www.anu.edu.au", "Public Research University", 30, "ALL", False),
    ("University of Queensland", "Australia", "Brisbane", "https://www.uq.edu.au", "Public Research University", 40, "ALL", False),
    ("University of Western Australia", "Australia", "Perth", "https://www.uwa.edu.au", "Public Research University", 77, "ALL", False),
    ("University of Adelaide", "Australia", "Adelaide", "https://www.adelaide.edu.au", "Public Research University", 82, "ALL", False),
    ("RMIT University", "Australia", "Melbourne", "https://www.rmit.edu.au", "Public University", 123, "ALL", True),
    ("Deakin University", "Australia", "Melbourne", "https://www.deakin.edu.au", "Public University", 197, "ALL", True),
    ("University of Wollongong", "Australia", "Wollongong", "https://www.uow.edu.au", "Public Research University", 167, "ALL", False),
    ("Macquarie University", "Australia", "Sydney", "https://www.mq.edu.au", "Public Research University", 133, "ALL", False),
    ("University of Technology Sydney", "Australia", "Sydney", "https://www.uts.edu.au", "Public University", 88, "ALL", True),
    ("Curtin University", "Australia", "Perth", "https://www.curtin.edu.au", "Public University", 174, "ALL", False),
    ("Griffith University", "Australia", "Gold Coast", "https://www.griffith.edu.au", "Public University", 203, "ALL", True),
    ("La Trobe University", "Australia", "Melbourne", "https://www.latrobe.edu.au", "Public University", 217, "ALL", False),
    ("Western Sydney University", "Australia", "Sydney", "https://www.westernsydney.edu.au", "Public University", 375, "ALL", False),
    ("University of Newcastle", "Australia", "Newcastle (AU)", "https://www.newcastle.edu.au", "Public University", 179, "ALL", False),
    ("Flinders University", "Australia", "Adelaide", "https://www.flinders.edu.au", "Public University", 380, "ALL", False),
    ("Murdoch University", "Australia", "Perth", "https://www.murdoch.edu.au", "Public University", 431, "ALL", False),
    ("University of Tasmania", "Australia", "Hobart", "https://www.utas.edu.au", "Public University", 293, "ALL", False),
    ("Swinburne University of Technology", "Australia", "Melbourne", "https://www.swinburne.edu.au", "Technological University", 285, "ALL", True),
    ("Queensland University of Technology", "Australia", "Brisbane", "https://www.qut.edu.au", "Technological University", 213, "ALL", True),
    ("University of South Australia", "Australia", "Adelaide", "https://www.unisa.edu.au", "Public University", 340, "ALL", True),
    ("Charles Darwin University", "Australia", "Darwin", "https://www.cdu.edu.au", "Public University", 621, "ALL", False),
    ("Bond University", "Australia", "Gold Coast", "https://www.bond.edu.au", "Private University", 600, "ALL", False),
    ("Torrens University Australia", "Australia", "Sydney", "https://www.torrens.edu.au", "Private University", None, "ALL", False),

    # ---- Germany (22) ----
    ("Technical University of Munich", "Germany", "Munich", "https://www.tum.de", "Public Research University", 28, "ALL", True),
    ("RWTH Aachen University", "Germany", "Aachen", "https://www.rwth-aachen.de", "Public Research University", 99, "TECH", True),
    ("Technical University of Berlin", "Germany", "Berlin", "https://www.tu.berlin", "Public Research University", 147, "TECH", True),
    ("University of Stuttgart", "Germany", "Stuttgart", "https://www.uni-stuttgart.de", "Public Research University", 314, "TECH", True),
    ("Heidelberg University", "Germany", "Heidelberg", "https://www.uni-heidelberg.de", "Public Research University", 84, "ALL", False),
    ("LMU Munich", "Germany", "Munich", "https://www.lmu.de", "Public Research University", 59, "ALL", False),
    ("Freie Universität Berlin", "Germany", "Berlin", "https://www.fu-berlin.de", "Public Research University", 97, "ALL", False),
    ("Humboldt University of Berlin", "Germany", "Berlin", "https://www.hu-berlin.de", "Public Research University", 126, "ALL", False),
    ("Karlsruhe Institute of Technology", "Germany", "Karlsruhe", "https://www.kit.edu", "Public Research University", 102, "TECH", True),
    ("TU Dresden", "Germany", "Dresden", "https://www.tu-dresden.de", "Public Research University", 246, "TECH", True),
    ("University of Hamburg", "Germany", "Hamburg", "https://www.uni-hamburg.de", "Public Research University", 191, "ALL", False),
    ("Goethe University Frankfurt", "Germany", "Frankfurt", "https://www.uni-frankfurt.de", "Public Research University", 302, "ALL", False),
    ("University of Mannheim", "Germany", "Mannheim", "https://www.uni-mannheim.de", "Public Research University", 418, "ALL", False),
    ("TU Darmstadt", "Germany", "Darmstadt", "https://www.tu-darmstadt.de", "Public Research University", 260, "TECH", True),
    ("University of Freiburg", "Germany", "Freiburg", "https://www.uni-freiburg.de", "Public Research University", 192, "ALL", False),
    ("University of Bonn", "Germany", "Bonn", "https://www.uni-bonn.de", "Public Research University", 201, "ALL", False),
    ("University of Cologne", "Germany", "Cologne", "https://www.uni-koeln.de", "Public Research University", 268, "ALL", False),
    ("Frankfurt School of Finance & Management", "Germany", "Frankfurt", "https://www.frankfurt-school.de", "Business School", None, "BIZ", False),
    ("ESMT Berlin", "Germany", "Berlin", "https://esmt.berlin", "Business School", None, "BIZ", False),
    ("WHU – Otto Beisheim School of Management", "Germany", "Vallendar", "https://www.whu.edu", "Business School", None, "BIZ", False),
    ("Munich University of Applied Sciences", "Germany", "Munich", "https://www.hm.edu", "University of Applied Sciences", None, "ALL", True),
    ("SRH Berlin University of Applied Sciences", "Germany", "Berlin", "https://www.srh-berlin.de", "University of Applied Sciences", None, "ALL", True),

    # ---- Ireland (13) ----
    ("Trinity College Dublin", "Ireland", "Dublin", "https://www.tcd.ie", "Public Research University", 87, "ALL", False),
    ("University College Dublin", "Ireland", "Dublin", "https://www.ucd.ie", "Public Research University", 126, "ALL", False),
    ("Dublin City University", "Ireland", "Dublin", "https://www.dcu.ie", "Public Research University", 421, "ALL", True),
    ("University of Limerick", "Ireland", "Limerick", "https://www.ul.ie", "Public Research University", 426, "ALL", True),
    ("University of Galway", "Ireland", "Galway", "https://www.universityofgalway.ie", "Public Research University", 273, "ALL", False),
    ("University College Cork", "Ireland", "Cork", "https://www.ucc.ie", "Public Research University", 292, "ALL", False),
    ("Maynooth University", "Ireland", "Maynooth", "https://www.maynoothuniversity.ie", "Public University", 780, "ALL", True),
    ("Technological University Dublin", "Ireland", "Dublin", "https://www.tudublin.ie", "Technological University", 851, "ALL", True),
    ("Munster Technological University", "Ireland", "Cork", "https://www.mtu.ie", "Technological University", None, "ALL", True),
    ("South East Technological University", "Ireland", "Waterford", "https://www.setu.ie", "Technological University", None, "ALL", True),
    ("National College of Ireland", "Ireland", "Dublin", "https://www.ncirl.ie", "Private University College", None, "ALL", True),
    ("Griffith College Dublin", "Ireland", "Dublin", "https://www.griffith.ie", "Private University College", None, "ALL", False),
    ("Dublin Business School", "Ireland", "Dublin", "https://www.dbs.ie", "Private University College", None, "BIZ", False),

    # ---- New Zealand (9) ----
    ("University of Auckland", "New Zealand", "Auckland", "https://www.auckland.ac.nz", "Public Research University", 65, "ALL", False),
    ("University of Otago", "New Zealand", "Dunedin", "https://www.otago.ac.nz", "Public Research University", 214, "ALL", False),
    ("Victoria University of Wellington", "New Zealand", "Wellington", "https://www.wgtn.ac.nz", "Public Research University", 244, "ALL", False),
    ("University of Canterbury", "New Zealand", "Christchurch", "https://www.canterbury.ac.nz", "Public Research University", 261, "ALL", False),
    ("Massey University", "New Zealand", "Palmerston North", "https://www.massey.ac.nz", "Public Research University", 239, "ALL", False),
    ("University of Waikato", "New Zealand", "Hamilton (NZ)", "https://www.waikato.ac.nz", "Public Research University", 235, "ALL", False),
    ("Auckland University of Technology", "New Zealand", "Auckland", "https://www.aut.ac.nz", "Technological University", 412, "ALL", True),
    ("Lincoln University", "New Zealand", "Christchurch", "https://www.lincoln.ac.nz", "Public University", 362, "ALL", False),
    ("Unitec Institute of Technology", "New Zealand", "Auckland", "https://www.unitec.ac.nz", "Public College / Polytechnic", None, "ALL", True),

    # ---- France (18) ----
    ("Sorbonne University", "France", "Paris", "https://www.sorbonne-universite.fr", "Public Research University", 63, "ALL", False),
    ("ESSEC Business School", "France", "Paris", "https://www.essec.edu", "Business School", None, "BIZ", False),
    ("HEC Paris", "France", "Paris", "https://www.hec.edu", "Business School", None, "BIZ", False),
    ("Sciences Po", "France", "Paris", "https://www.sciencespo.fr", "Public Research University", 319, "BIZ", False),
    ("ESCP Business School", "France", "Paris", "https://www.escp.eu", "Business School", None, "BIZ", False),
    ("EDHEC Business School", "France", "Lille", "https://www.edhec.edu", "Business School", None, "BIZ", False),
    ("INSEAD", "France", "Fontainebleau", "https://www.insead.edu", "Business School", None, "BIZ", False),
    ("École Polytechnique", "France", "Paris", "https://www.polytechnique.edu", "Public Research University", 46, "TECH", False),
    ("Université PSL", "France", "Paris", "https://www.psl.eu", "Public Research University", 24, "ALL", False),
    ("Université Grenoble Alpes", "France", "Grenoble", "https://www.univ-grenoble-alpes.fr", "Public Research University", 294, "ALL", False),
    ("Université de Lyon", "France", "Lyon", "https://www.universite-lyon.fr", "Public Research University", 362, "ALL", False),
    ("CentraleSupélec", "France", "Paris", "https://www.centralesupelec.fr", "Public Research University", 138, "TECH", True),
    ("EM Lyon Business School", "France", "Lyon", "https://www.em-lyon.com", "Business School", None, "BIZ", False),
    ("Grenoble Ecole de Management", "France", "Grenoble", "https://www.grenoble-em.com", "Business School", None, "BIZ", False),
    ("SKEMA Business School", "France", "Lille", "https://www.skema.edu", "Business School", None, "BIZ", False),
    ("Audencia Business School", "France", "Nantes", "https://www.audencia.com", "Business School", None, "BIZ", False),
    ("Télécom Paris", "France", "Paris", "https://www.telecom-paris.fr", "Public Research University", 188, "TECH", True),
    ("EPITA School of Engineering and Computer Science", "France", "Paris", "https://www.epita.fr", "Private University", None, "TECH", True),

    # ---- Netherlands (17) ----
    ("University of Amsterdam", "Netherlands", "Amsterdam", "https://www.uva.nl", "Public Research University", 55, "ALL", False),
    ("Delft University of Technology", "Netherlands", "Delft", "https://www.tudelft.nl", "Public Research University", 49, "TECH", True),
    ("Erasmus University Rotterdam", "Netherlands", "Rotterdam", "https://www.eur.nl", "Public Research University", 176, "ALL", False),
    ("Utrecht University", "Netherlands", "Utrecht", "https://www.uu.nl", "Public Research University", 105, "ALL", False),
    ("Leiden University", "Netherlands", "Leiden", "https://www.universiteitleiden.nl", "Public Research University", 126, "ALL", False),
    ("University of Groningen", "Netherlands", "Groningen", "https://www.rug.nl", "Public Research University", 139, "ALL", False),
    ("Vrije Universiteit Amsterdam", "Netherlands", "Amsterdam", "https://www.vu.nl", "Public Research University", 110, "ALL", False),
    ("Wageningen University", "Netherlands", "Wageningen", "https://www.wur.nl", "Public Research University", 155, "TECH", False),
    ("Maastricht University", "Netherlands", "Maastricht", "https://www.maastrichtuniversity.nl", "Public Research University", 233, "ALL", False),
    ("Eindhoven University of Technology", "Netherlands", "Eindhoven", "https://www.tue.nl", "Public Research University", 136, "TECH", True),
    ("University of Twente", "Netherlands", "Enschede", "https://www.utwente.nl", "Public Research University", 210, "TECH", True),
    ("Radboud University", "Netherlands", "Nijmegen", "https://www.ru.nl", "Public Research University", 222, "ALL", False),
    ("Tilburg University", "Netherlands", "Tilburg", "https://www.tilburguniversity.edu", "Public Research University", 296, "ALL", False),
    ("Nyenrode Business University", "Netherlands", "Breukelen", "https://www.nyenrode.nl", "Business School", None, "BIZ", False),
    ("Amsterdam University of Applied Sciences", "Netherlands", "Amsterdam", "https://www.amsterdamuas.com", "University of Applied Sciences", None, "ALL", True),
    ("Fontys University of Applied Sciences", "Netherlands", "Eindhoven", "https://www.fontys.edu", "University of Applied Sciences", None, "ALL", True),
    ("The Hague University of Applied Sciences", "Netherlands", "The Hague", "https://www.thehagueuniversity.com", "University of Applied Sciences", None, "ALL", True),

    # ---- Singapore (7) ----
    ("National University of Singapore", "Singapore", "Singapore", "https://www.nus.edu.sg", "Public Research University", 8, "ALL", True),
    ("Nanyang Technological University", "Singapore", "Singapore", "https://www.ntu.edu.sg", "Public Research University", 15, "ALL", True),
    ("Singapore Management University", "Singapore", "Singapore", "https://www.smu.edu.sg", "Public University", 585, "ALL", True),
    ("Singapore University of Technology and Design", "Singapore", "Singapore", "https://www.sutd.edu.sg", "Public University", 440, "TECH", True),
    ("Singapore Institute of Technology", "Singapore", "Singapore", "https://www.singaporetech.edu.sg", "University of Applied Sciences", None, "TECH", True),
    ("SIM Global Education", "Singapore", "Singapore", "https://www.sim.edu.sg", "Private University College", None, "ALL", False),
    ("James Cook University Singapore", "Singapore", "Singapore", "https://www.jcu.edu.sg", "Private University", None, "ALL", False),

    # =====================================================================
    # EXPANSION PACK (v5) — coverage for previously-empty legitimate cities
    # =====================================================================
    # ---- USA expansion (30) ----
    ("California State University, East Bay", "USA", "Hayward", "https://www.csueastbay.edu", "Public University", None, "ALL", True),
    ("San Francisco State University", "USA", "San Francisco", "https://www.sfsu.edu", "Public University", None, "ALL", False),
    ("California State University, Long Beach", "USA", "Long Beach", "https://www.csulb.edu", "Public University", None, "ALL", False),
    ("California State University, Fullerton", "USA", "Fullerton", "https://www.fullerton.edu", "Public University", None, "ALL", False),
    ("Santa Clara University", "USA", "Santa Clara", "https://www.scu.edu", "Private University", None, "ALL", True),
    ("University of California, Davis", "USA", "Davis", "https://www.ucdavis.edu", "Public Research University", 118, "ALL", False),
    ("University of California, Irvine", "USA", "Irvine", "https://www.uci.edu", "Public Research University", 235, "ALL", False),
    ("University of California, Santa Barbara", "USA", "Santa Barbara", "https://www.ucsb.edu", "Public Research University", 178, "ALL", False),
    ("University of California, Santa Cruz", "USA", "Santa Cruz", "https://www.ucsc.edu", "Public Research University", 328, "ALL", False),
    ("University of California, Riverside", "USA", "Riverside", "https://www.ucr.edu", "Public Research University", 403, "ALL", False),
    ("Drexel University", "USA", "Philadelphia", "https://www.drexel.edu", "Private Research University", 461, "ALL", True),
    ("Temple University", "USA", "Philadelphia", "https://www.temple.edu", "Public Research University", 751, "ALL", False),
    ("Fordham University", "USA", "New York", "https://www.fordham.edu", "Private University", 740, "ALL", False),
    ("Pace University", "USA", "New York", "https://www.pace.edu", "Private University", None, "ALL", True),
    ("DePaul University", "USA", "Chicago", "https://www.depaul.edu", "Private University", None, "ALL", True),
    ("University of Illinois Chicago", "USA", "Chicago", "https://www.uic.edu", "Public Research University", 285, "ALL", False),
    ("George Washington University", "USA", "Washington DC", "https://www.gwu.edu", "Private Research University", 355, "ALL", False),
    ("George Mason University", "USA", "Fairfax", "https://www.gmu.edu", "Public Research University", 580, "ALL", False),
    ("University of Maryland, College Park", "USA", "College Park", "https://www.umd.edu", "Public Research University", 156, "ALL", False),
    ("University of Pittsburgh", "USA", "Pittsburgh", "https://www.pitt.edu", "Public Research University", 148, "ALL", False),
    ("Case Western Reserve University", "USA", "Cleveland", "https://www.case.edu", "Private Research University", 176, "ALL", True),
    ("University of Cincinnati", "USA", "Cincinnati", "https://www.uc.edu", "Public Research University", 566, "ALL", True),
    ("University of Utah", "USA", "Salt Lake City", "https://www.utah.edu", "Public Research University", 328, "ALL", False),
    ("University of Arizona", "USA", "Tucson", "https://www.arizona.edu", "Public Research University", 265, "ALL", False),
    ("University of Oregon", "USA", "Eugene", "https://www.uoregon.edu", "Public Research University", 731, "ALL", False),
    ("Oregon State University", "USA", "Corvallis", "https://www.oregonstate.edu", "Public Research University", 351, "ALL", False),
    ("University of Texas at Dallas", "USA", "Dallas", "https://www.utdallas.edu", "Public Research University", 531, "ALL", True),
    ("University of Houston", "USA", "Houston", "https://www.uh.edu", "Public Research University", 651, "ALL", False),
    ("North Carolina State University", "USA", "Raleigh", "https://www.ncsu.edu", "Public Research University", 285, "ALL", True),
    ("Virginia Tech", "USA", "Blacksburg", "https://www.vt.edu", "Public Research University", 296, "ALL", False),

    # ---- Canada expansion (12) ----
    ("Toronto Metropolitan University (TMU)", "Canada", "Toronto", "https://www.torontomu.ca", "Public University", 850, "ALL", True),
    ("Wilfrid Laurier University", "Canada", "Waterloo", "https://www.wlu.ca", "Public University", None, "ALL", True),
    ("Trent University", "Canada", "Peterborough", "https://www.trentu.ca", "Public University", None, "ALL", True),
    ("Lakehead University", "Canada", "Thunder Bay", "https://www.lakeheadu.ca", "Public University", None, "ALL", True),
    ("University of Regina", "Canada", "Regina", "https://www.uregina.ca", "Public University", None, "ALL", True),
    ("Concordia University of Edmonton", "Canada", "Edmonton", "https://www.concordia.ab.ca", "Private University", None, "ALL", False),
    ("Thompson Rivers University", "Canada", "Kamloops", "https://www.tru.ca", "Public University", None, "ALL", True),
    ("Vancouver Island University", "Canada", "Nanaimo", "https://www.viu.ca", "Public University", None, "ALL", True),
    ("University of Northern British Columbia", "Canada", "Prince George", "https://www.unbc.ca", "Public University", None, "ALL", False),
    ("Ontario Tech University", "Canada", "Oshawa", "https://ontariotechu.ca", "Public University", None, "TECH", True),
    ("Algoma University", "Canada", "Sault Ste. Marie", "https://algomau.ca", "Public University", None, "ALL", False),
    ("Cape Breton University", "Canada", "Sydney (NS)", "https://www.cbu.ca", "Public University", None, "ALL", True),

    # ---- UK expansion (18) ----
    ("University of Kent", "United Kingdom", "Canterbury", "https://www.kent.ac.uk", "Public University", 380, "ALL", False),
    ("University of East Anglia", "United Kingdom", "Norwich", "https://www.uea.ac.uk", "Public Research University", 295, "ALL", False),
    ("University of Essex", "United Kingdom", "Colchester", "https://www.essex.ac.uk", "Public Research University", 459, "ALL", False),
    ("Swansea University", "United Kingdom", "Swansea", "https://www.swansea.ac.uk", "Public Research University", 298, "ALL", False),
    ("Bangor University", "United Kingdom", "Bangor", "https://www.bangor.ac.uk", "Public University", 481, "ALL", False),
    ("University of Stirling", "United Kingdom", "Stirling", "https://www.stir.ac.uk", "Public University", 500, "ALL", False),
    ("University of Hull", "United Kingdom", "Hull", "https://www.hull.ac.uk", "Public University", 551, "ALL", False),
    ("University of Plymouth", "United Kingdom", "Plymouth", "https://www.plymouth.ac.uk", "Public University", 601, "ALL", False),
    ("University of Portsmouth", "United Kingdom", "Portsmouth", "https://www.port.ac.uk", "Public University", 590, "ALL", False),
    ("Bournemouth University", "United Kingdom", "Bournemouth", "https://www.bournemouth.ac.uk", "Public University", None, "ALL", True),
    ("University of Bradford", "United Kingdom", "Bradford", "https://www.bradford.ac.uk", "Public University", None, "ALL", True),
    ("University of Huddersfield", "United Kingdom", "Huddersfield", "https://www.hud.ac.uk", "Public University", None, "ALL", True),
    ("Keele University", "United Kingdom", "Keele", "https://www.keele.ac.uk", "Public University", 671, "ALL", False),
    ("University of Lincoln", "United Kingdom", "Lincoln", "https://www.lincoln.ac.uk", "Public University", None, "ALL", False),
    ("De Montfort University", "United Kingdom", "Leicester", "https://www.dmu.ac.uk", "Public University", None, "ALL", True),
    ("Sheffield Hallam University", "United Kingdom", "Sheffield", "https://www.shu.ac.uk", "Public University", None, "ALL", True),
    ("Northumbria University", "United Kingdom", "Newcastle", "https://www.northumbria.ac.uk", "Public University", 651, "ALL", True),
    ("University of Salford", "United Kingdom", "Salford", "https://www.salford.ac.uk", "Public University", None, "ALL", True),

    # ---- Australia expansion (10) ----
    ("Edith Cowan University", "Australia", "Perth", "https://www.ecu.edu.au", "Public University", 529, "ALL", True),
    ("James Cook University", "Australia", "Townsville", "https://www.jcu.edu.au", "Public University", 445, "ALL", False),
    ("University of Southern Queensland", "Australia", "Toowoomba", "https://www.unisq.edu.au", "Public University", None, "ALL", False),
    ("Central Queensland University", "Australia", "Rockhampton", "https://www.cqu.edu.au", "Public University", 495, "ALL", True),
    ("Southern Cross University", "Australia", "Lismore", "https://www.scu.edu.au", "Public University", None, "ALL", False),
    ("Charles Sturt University", "Australia", "Wagga Wagga", "https://www.csu.edu.au", "Public University", None, "ALL", True),
    ("University of New England (Australia)", "Australia", "Armidale", "https://www.une.edu.au", "Public University", None, "ALL", False),
    ("Federation University Australia", "Australia", "Ballarat", "https://federation.edu.au", "Public University", None, "ALL", True),
    ("University of Canberra", "Australia", "Canberra", "https://www.canberra.edu.au", "Public University", 403, "ALL", True),
    ("Victoria University (Melbourne)", "Australia", "Melbourne", "https://www.vu.edu.au", "Public University", 741, "ALL", True),

    # ---- Germany expansion (10) ----
    ("University of Münster", "Germany", "Münster", "https://www.uni-muenster.de", "Public Research University", 331, "ALL", False),
    ("University of Göttingen", "Germany", "Göttingen", "https://www.uni-goettingen.de", "Public Research University", 232, "ALL", False),
    ("University of Leipzig", "Germany", "Leipzig", "https://www.uni-leipzig.de", "Public Research University", 464, "ALL", False),
    ("Leibniz University Hannover", "Germany", "Hannover", "https://www.uni-hannover.de", "Public Research University", 465, "TECH", True),
    ("University of Bremen", "Germany", "Bremen", "https://www.uni-bremen.de", "Public Research University", None, "ALL", False),
    ("Friedrich-Alexander-Universität Erlangen-Nürnberg", "Germany", "Erlangen", "https://www.fau.de", "Public Research University", 236, "TECH", True),
    ("University of Konstanz", "Germany", "Konstanz", "https://www.uni-konstanz.de", "Public Research University", None, "ALL", False),
    ("Jacobs University Bremen (Constructor University)", "Germany", "Bremen", "https://constructor.university", "Private University", None, "ALL", True),
    ("GISMA Business School", "Germany", "Potsdam", "https://www.gisma.com", "Business School", None, "BIZ", False),
    ("Berlin School of Business and Innovation", "Germany", "Berlin", "https://www.berlinsbi.com", "Private University College", None, "BIZ", False),

    # ---- Ireland expansion (4) ----
    ("Dundalk Institute of Technology", "Ireland", "Dundalk", "https://www.dkit.ie", "Technological University", None, "ALL", True),
    ("Atlantic Technological University", "Ireland", "Sligo", "https://www.atu.ie", "Technological University", None, "ALL", True),
    ("Technological University of the Shannon", "Ireland", "Athlone", "https://www.tus.ie", "Technological University", None, "ALL", True),
    ("RCSI University of Medicine and Health Sciences", "Ireland", "Dublin", "https://www.rcsi.com", "Private University", None, "ALL", False),

    # ---- New Zealand expansion (3) ----
    ("Eastern Institute of Technology", "New Zealand", "Napier", "https://www.eit.ac.nz", "Public College / Polytechnic", None, "ALL", True),
    ("Otago Polytechnic", "New Zealand", "Dunedin", "https://www.op.ac.nz", "Public College / Polytechnic", None, "ALL", True),
    ("Waikato Institute of Technology (Wintec)", "New Zealand", "Hamilton (NZ)", "https://www.wintec.ac.nz", "Public College / Polytechnic", None, "ALL", True),

    # ---- France expansion (6) ----
    ("Université de Montpellier", "France", "Montpellier", "https://www.umontpellier.fr", "Public Research University", 382, "ALL", False),
    ("Université de Strasbourg", "France", "Strasbourg", "https://www.unistra.fr", "Public Research University", 421, "ALL", False),
    ("Université de Bordeaux", "France", "Bordeaux", "https://www.u-bordeaux.fr", "Public Research University", 412, "ALL", False),
    ("Université de Rennes", "France", "Rennes", "https://www.univ-rennes.fr", "Public Research University", None, "ALL", False),
    ("NEOMA Business School", "France", "Reims", "https://www.neoma-bs.com", "Business School", None, "BIZ", False),
    ("KEDGE Business School", "France", "Bordeaux", "https://www.kedge.edu", "Business School", None, "BIZ", False),

    # ---- Netherlands expansion (4) ----
    ("Hanze University of Applied Sciences", "Netherlands", "Groningen", "https://www.hanze.nl", "University of Applied Sciences", None, "ALL", True),
    ("HAN University of Applied Sciences", "Netherlands", "Arnhem", "https://www.han.nl", "University of Applied Sciences", None, "ALL", True),
    ("Saxion University of Applied Sciences", "Netherlands", "Enschede", "https://www.saxion.edu", "University of Applied Sciences", None, "ALL", True),
    ("Rotterdam University of Applied Sciences", "Netherlands", "Rotterdam", "https://www.rotterdamuas.com", "University of Applied Sciences", None, "ALL", True),

    # ---- Singapore expansion (2) ----
    ("Singapore University of Social Sciences", "Singapore", "Singapore", "https://www.suss.edu.sg", "Public University", None, "ALL", True),
    ("Kaplan Singapore", "Singapore", "Singapore", "https://www.kaplan.com.sg", "Private University College", None, "ALL", False),
]

DATA_VERSION = "v5-expansion"

# ---------------------------------------------------------------------------
# CITY INTELLIGENCE — aliases and metropolitan regions, so alternate
# spellings resolve and near-miss cities fall back to their metro area
# instead of "no universities found".
# ---------------------------------------------------------------------------

# alias (lowercase) -> canonical city name as used in UNIVERSITY_SEED / lists
CITY_ALIASES = {
    "nyc": "New York", "new york city": "New York", "manhattan": "New York",
    "brooklyn": "New York", "queens": "New York",
    "sf": "San Francisco", "san fran": "San Francisco", "frisco": "San Francisco",
    "la": "Los Angeles", "los angles": "Los Angeles",
    "dc": "Washington DC", "washington": "Washington DC", "washington d.c.": "Washington DC",
    "philly": "Philadelphia", "chi-town": "Chicago",
    "silicon valley": "San Jose", "bay area": "San Francisco",
    "boston area": "Boston", "cambridge (us)": "Cambridge",
    "urbana-champaign": "Champaign", "urbana champaign": "Champaign",
    "college park": "College Park", "ann arbour": "Ann Arbor",
    "pitt": "Pittsburgh", "slc": "Salt Lake City",
    "toronto gta": "Toronto", "gta": "Toronto", "scarborough": "Toronto",
    "north york": "Toronto", "etobicoke": "Toronto",
    "kitchener-waterloo": "Waterloo", "kw": "Waterloo", "tri-city": "Waterloo",
    "montreal qc": "Montreal", "montréal": "Montreal",
    "van": "Vancouver", "metro vancouver": "Vancouver",
    "quebec": "Quebec City", "québec": "Quebec City", "ott": "Ottawa",
    "london uk": "London", "greater london": "London", "central london": "London",
    "brum": "Birmingham", "geordie": "Newcastle", "newcastle upon tyne": "Newcastle",
    "oxford uk": "Oxford", "cambridge uk": "Cambridge",
    "edi": "Edinburgh", "glasgow city": "Glasgow",
    "sydney nsw": "Sydney", "greater sydney": "Sydney", "parramatta": "Sydney",
    "melb": "Melbourne", "greater melbourne": "Melbourne", "geelong region": "Geelong",
    "brissy": "Brisbane", "goldie": "Gold Coast",
    "muenchen": "Munich", "münchen": "Munich", "cologne (köln)": "Cologne", "köln": "Cologne",
    "koln": "Cologne", "frankfurt am main": "Frankfurt", "nurnberg": "Nuremberg",
    "nürnberg": "Nuremberg", "hanover": "Hannover",
    "dublin city": "Dublin", "baile átha cliath": "Dublin",
    "akl": "Auckland", "welly": "Wellington", "chch": "Christchurch",
    "paris france": "Paris", "île-de-france": "Paris", "ile-de-france": "Paris",
    "marseilles": "Marseille", "lyons": "Lyon",
    "amsterdam nl": "Amsterdam", "den haag": "The Hague", "the hague (den haag)": "The Hague",
    "s'hertogenbosch": "Den Bosch", "sg": "Singapore", "singapore city": "Singapore",
}

# canonical metro hub -> nearby cities/towns whose students would realistically
# study there. Used as a LAST-RESORT fallback: if the selected city has no
# universities, we search its metro hub before giving up. (city -> hub)
METRO_FALLBACK = {
    # US Bay Area & satellites
    "Hayward": "Berkeley", "Oakland": "Berkeley", "Fremont": "San Jose",
    "Palo Alto": "Stanford", "Sunnyvale": "San Jose", "Mountain View": "San Jose",
    "Berkeley": "San Francisco", "Santa Cruz": "San Jose",
    # other US
    "Jersey City": "New York", "Newark": "New York", "Hoboken": "New York",
    "Evanston": "Chicago", "Arlington": "Washington DC", "Fairfax": "Washington DC",
    "College Park": "Washington DC", "Long Beach": "Los Angeles",
    "Pasadena": "Los Angeles", "Irvine": "Los Angeles", "Fullerton": "Los Angeles",
    "Riverside": "Los Angeles", "Provo": "Salt Lake City", "Fort Worth": "Dallas",
    "Denton": "Dallas", "Amherst": "Boston", "Sacramento": "Davis",
    "Worcester": "Boston", "Providence": "Boston", "New Brunswick": "New York",
    "Stony Brook": "New York", "Corvallis": "Eugene", "Richmond": "Charlottesville",
    # Canada
    "Mississauga": "Toronto", "Brampton": "Toronto", "Markham": "Toronto",
    "Vaughan": "Toronto", "Oshawa": "Toronto", "Burlington": "Hamilton (ON)",
    "St. Catharines": "Hamilton (ON)", "Welland": "Hamilton (ON)",
    "Surrey": "Vancouver", "Richmond (BC)": "Vancouver", "Langley": "Vancouver",
    "Abbotsford": "Vancouver", "Chilliwack": "Vancouver", "Nanaimo": "Victoria",
    "Sherbrooke": "Montreal", "Trois-Rivières": "Montreal", "Barrie": "Toronto",
    "Brandon": "Winnipeg", "Moncton": "Fredericton",
    "Saint John": "Fredericton", "Charlottetown": "Halifax", "Sarnia": "London (ON)",
    "North Bay": "Toronto", "Peterborough": "Toronto", "Kelowna": "Kamloops",
    "Sudbury": "Toronto",
    # UK
    "Luton": "London", "Chelmsford": "London",
    "Milton Keynes": "London",
    "Bolton": "Manchester", "Preston": "Manchester",
    "Wolverhampton": "Birmingham", "Derby": "Nottingham", "Stoke-on-Trent": "Keele",
    "Middlesbrough": "Newcastle", "Chester": "Liverpool",
    "Gloucester": "Bristol", "Cheltenham": "Bristol", "Northampton": "Coventry",
    # Australia
    "Bendigo": "Melbourne", "Geelong": "Melbourne",
    "Bathurst": "Wagga Wagga",
    "Sunshine Coast": "Brisbane", "Cairns": "Townsville",
    "Launceston": "Hobart", "Albury": "Wagga Wagga", "Mackay": "Rockhampton",
    # Germany
    "Potsdam": "Berlin", "Darmstadt": "Frankfurt", "Mainz": "Frankfurt",
    "Wiesbaden": "Frankfurt", "Mannheim": "Heidelberg", "Karlsruhe": "Stuttgart",
    "Augsburg": "Munich", "Regensburg": "Munich", "Nuremberg": "Erlangen",
    "Bochum": "Cologne", "Duisburg": "Cologne", "Wuppertal": "Cologne",
    "Bonn": "Cologne", "Düsseldorf": "Cologne", "Kiel": "Hamburg", "Lübeck": "Hamburg",
    "Tübingen": "Stuttgart", "Ulm": "Stuttgart", "Jena": "Leipzig", "Halle": "Leipzig",
    "Magdeburg": "Leipzig", "Kassel": "Göttingen", "Braunschweig": "Hannover",
    "Dortmund": "Cologne", "Essen": "Cologne",
    # Ireland
    "Maynooth": "Dublin", "Drogheda": "Dublin",
    "Kilkenny": "Waterford", "Carlow": "Waterford", "Tralee": "Cork",
    "Letterkenny": "Sligo",
    # NZ
    "Tauranga": "Hamilton (NZ)", "Rotorua": "Hamilton (NZ)",
    "Nelson": "Wellington", "Invercargill": "Dunedin", "Whangārei": "Auckland",
    "New Plymouth": "Palmerston North",
    # France
    "Versailles": "Paris", "Cergy": "Paris", "Orléans": "Paris",
    "Rouen": "Paris", "Amiens": "Lille", "Tours": "Nantes",
    "Angers": "Nantes", "Le Mans": "Nantes", "Dijon": "Lyon",
    "Saint-Étienne": "Lyon", "Clermont-Ferrand": "Lyon", "Annecy": "Grenoble",
    "Marseille": "Montpellier", "Aix-en-Provence": "Montpellier",
    "Toulon": "Montpellier", "Nîmes": "Montpellier",
    "Perpignan": "Montpellier", "Avignon": "Montpellier", "Pau": "Bordeaux",
    "La Rochelle": "Bordeaux", "Poitiers": "Bordeaux", "Limoges": "Bordeaux",
    "Nancy": "Strasbourg", "Metz": "Strasbourg", "Mulhouse": "Strasbourg",
    "Besançon": "Strasbourg", "Caen": "Paris", "Brest": "Rennes", "Le Havre": "Paris",
    "Nice": "Montpellier", "Troyes": "Paris", "Toulouse": "Bordeaux",
    # Netherlands
    "Haarlem": "Amsterdam", "Zwolle": "Enschede", "Leeuwarden": "Groningen",
    "Venlo": "Eindhoven", "Heerlen": "Maastricht", "Breda": "Tilburg",
    "Den Bosch": "Eindhoven", "Deventer": "Enschede", "Arnhem": "Nijmegen",
}

# Business schools treated as top-tier selective despite having no overall
# QS rank (QS ranks them in MBA tables, not the world university table).
ELITE_BUSINESS_SCHOOLS = {"INSEAD", "London Business School", "HEC Paris"}
STRONG_BUSINESS_SCHOOLS = {
    "ESSEC Business School", "ESCP Business School", "EDHEC Business School",
    "EM Lyon Business School", "ESMT Berlin", "WHU – Otto Beisheim School of Management",
    "Frankfurt School of Finance & Management", "Babson College", "Cranfield University",
}

# ---------------------------------------------------------------------------
# CITY LISTS for the city selector — comprehensive per-country coverage of
# recognized student/metro cities (NOT limited to cities that currently have
# a university in the seed; the UI allows selecting any of these and shows a
# gentle note when no universities are listed there yet). Auto-synced below
# so every seed city is always present too.
# ---------------------------------------------------------------------------

COUNTRY_CITIES = {
    "USA": [
        "Akron", "Albany", "Albuquerque", "Amherst", "Ann Arbor", "Arlington", "Atlanta", "Austin",
        "Bakersfield", "Baltimore", "Baton Rouge", "Berkeley", "Birmingham (AL)", "Bloomington",
        "Boise", "Boston", "Boulder", "Buffalo", "Cambridge", "Champaign", "Chapel Hill",
        "Charlotte", "Charlottesville", "Chattanooga", "Chicago", "Cincinnati", "Cleveland",
        "College Station", "Colorado Springs", "Columbia", "Columbus", "Corvallis", "Dallas",
        "Davis", "Dayton", "Denton", "Denver", "Des Moines", "Detroit", "Durham", "El Paso",
        "Eugene", "Evanston", "Fairfax", "Fayetteville", "Fort Collins", "Fort Worth", "Fresno",
        "Gainesville", "Grand Rapids", "Greensboro", "Hartford", "Hayward", "Honolulu", "Houston",
        "Indianapolis", "Iowa City", "Irvine", "Ithaca", "Jacksonville", "Jersey City",
        "Kansas City", "Knoxville", "Lafayette", "Lansing", "Las Vegas", "Lawrence", "Lexington",
        "Lincoln", "Little Rock", "Long Beach", "Los Angeles", "Louisville", "Lubbock", "Madison",
        "Memphis", "Miami", "Milwaukee", "Minneapolis", "Nashville", "New Brunswick", "New Haven",
        "New Orleans", "New York", "Newark", "Norfolk", "Norman", "Oakland", "Oklahoma City",
        "Omaha", "Orlando", "Pasadena", "Philadelphia", "Phoenix", "Pittsburgh", "Portland",
        "Princeton", "Providence", "Provo", "Raleigh", "Reno", "Richmond", "Riverside",
        "Rochester", "Sacramento", "Salt Lake City", "San Antonio", "San Diego", "San Francisco",
        "San Jose", "San Luis Obispo", "Santa Barbara", "Santa Clara", "Santa Cruz", "Seattle",
        "Spokane", "Springfield", "St. Louis", "Stanford", "State College", "Stony Brook",
        "Syracuse", "Tallahassee", "Tampa", "Tempe", "Toledo", "Tucson", "Tulsa", "University Park",
        "Urbana", "Virginia Beach", "Washington DC", "West Lafayette", "Wichita", "Worcester",
    ],
    "Canada": [
        "Abbotsford", "Barrie", "Brampton", "Brandon", "Burlington", "Burnaby", "Calgary",
        "Charlottetown", "Chilliwack", "Edmonton", "Fredericton", "Guelph", "Halifax",
        "Hamilton (ON)", "Kamloops", "Kelowna", "Kingston", "Kitchener", "Langley", "Lethbridge",
        "London (ON)", "Markham", "Mississauga", "Moncton", "Montreal", "Nanaimo", "North Bay",
        "Oshawa", "Ottawa", "Peterborough", "Prince George", "Quebec City", "Regina", "Richmond (BC)",
        "Saint John", "Sarnia", "Saskatoon", "Sault Ste. Marie", "Sherbrooke", "St. Catharines",
        "St. John's", "Sudbury", "Surrey", "Thunder Bay", "Toronto", "Trois-Rivières", "Vancouver",
        "Vaughan", "Victoria", "Waterloo", "Welland", "Windsor", "Winnipeg",
    ],
    "United Kingdom": [
        "Aberdeen", "Bangor", "Bath", "Belfast", "Birmingham", "Bolton", "Bournemouth", "Bradford",
        "Brighton", "Bristol", "Cambridge", "Canterbury", "Cardiff", "Chelmsford", "Cheltenham",
        "Chester", "Colchester", "Coventry", "Cranfield", "Derby", "Dundee", "Durham", "Edinburgh",
        "Exeter", "Glasgow", "Gloucester", "Guildford", "Huddersfield", "Hull", "Keele", "Lancaster",
        "Leeds", "Leicester", "Lincoln", "Liverpool", "London", "Loughborough", "Luton", "Manchester",
        "Middlesbrough", "Milton Keynes", "Newcastle", "Northampton", "Norwich", "Nottingham",
        "Oxford", "Plymouth", "Portsmouth", "Preston", "Reading", "Salford", "Sheffield",
        "Southampton", "St Andrews", "Stirling", "Stoke-on-Trent", "Sunderland", "Swansea",
        "Wolverhampton", "York",
    ],
    "Australia": [
        "Adelaide", "Albury", "Armidale", "Ballarat", "Bathurst", "Bendigo", "Brisbane", "Cairns",
        "Canberra", "Darwin", "Geelong", "Gold Coast", "Hobart", "Launceston", "Lismore",
        "Mackay", "Melbourne", "Newcastle (AU)", "Perth", "Rockhampton", "Sunshine Coast", "Sydney",
        "Toowoomba", "Townsville", "Wagga Wagga", "Wollongong",
    ],
    "Germany": [
        "Aachen", "Augsburg", "Bayreuth", "Berlin", "Bielefeld", "Bochum", "Bonn", "Braunschweig",
        "Bremen", "Chemnitz", "Cologne", "Darmstadt", "Dortmund", "Dresden", "Duisburg",
        "Düsseldorf", "Erlangen", "Essen", "Frankfurt", "Freiburg", "Gießen", "Göttingen",
        "Halle", "Hamburg", "Hannover", "Heidelberg", "Ilmenau", "Jena", "Kaiserslautern",
        "Karlsruhe", "Kassel", "Kiel", "Konstanz", "Leipzig", "Lübeck", "Magdeburg", "Mainz",
        "Mannheim", "Marburg", "Munich", "Münster", "Nuremberg", "Oldenburg", "Osnabrück",
        "Paderborn", "Passau", "Potsdam", "Regensburg", "Rostock", "Saarbrücken", "Siegen",
        "Stuttgart", "Trier", "Tübingen", "Ulm", "Vallendar", "Weimar", "Wuppertal", "Würzburg",
    ],
    "Ireland": [
        "Athlone", "Carlow", "Cork", "Drogheda", "Dublin", "Dundalk", "Galway", "Kilkenny",
        "Letterkenny", "Limerick", "Maynooth", "Sligo", "Tralee", "Waterford",
    ],
    "New Zealand": [
        "Auckland", "Christchurch", "Dunedin", "Hamilton (NZ)", "Invercargill", "Napier",
        "Nelson", "New Plymouth", "Palmerston North", "Rotorua", "Tauranga", "Wellington", "Whangārei",
    ],
    "France": [
        "Aix-en-Provence", "Amiens", "Angers", "Annecy", "Avignon", "Besançon", "Bordeaux",
        "Brest", "Caen", "Cergy", "Clermont-Ferrand", "Dijon", "Fontainebleau", "Grenoble",
        "La Rochelle", "Le Havre", "Le Mans", "Lille", "Limoges", "Lyon", "Marseille",
        "Metz", "Montpellier", "Mulhouse", "Nancy", "Nantes", "Nice", "Nîmes", "Orléans",
        "Paris", "Pau", "Perpignan", "Poitiers", "Reims", "Rennes", "Rouen", "Saint-Étienne",
        "Orsay", "Palaiseau", "Sophia Antipolis", "Strasbourg", "Toulon", "Toulouse", "Tours", "Troyes", "Versailles",
    ],
    "Netherlands": [
        "Amsterdam", "Arnhem", "Breda", "Breukelen", "Delft", "Den Bosch", "Deventer",
        "Eindhoven", "Enschede", "Groningen", "Haarlem", "Heerlen", "Leeuwarden", "Leiden",
        "Maastricht", "Nijmegen", "Rotterdam", "The Hague", "Tilburg", "Utrecht", "Venlo",
        "Wageningen", "Zwolle",
    ],
    "Singapore": ["Singapore"],
    "Italy": ["Bologna", "Florence", "Genoa", "Mestre", "Milan", "Naples", "Padua",
              "Pisa", "Rome", "Trento", "Turin", "Venice"],
}

# Auto-sync: any seed city missing from the curated lists is appended, so the
# strict city filter can never exclude a city that actually exists in the DB.
for _name, _country, _city, *_rest in UNIVERSITY_SEED:
    _cities = COUNTRY_CITIES.setdefault(_country, [])
    if _city not in _cities:
        _cities.append(_city)
for _country in COUNTRY_CITIES:
    COUNTRY_CITIES[_country] = sorted(COUNTRY_CITIES[_country])

# ---------------------------------------------------------------------------
# TEXT POOLS reused by the synthesizer (kept from v3 for continuity).
# ---------------------------------------------------------------------------

FACILITY_POOL = [
    "Library", "Research Labs", "Sports Complex", "Career Center",
    "Student Housing", "Innovation Hub", "International Student Office",
    "Gym", "Health Center", "Co-working Spaces",
]

ELIGIBILITY_TEMPLATE = "Bachelor's degree with 60%+ or equivalent GPA; relevant undergraduate background preferred"

CAMPUS_HIGHLIGHTS = [
    "Modern campus with active student clubs and societies",
    "Compact urban campus with strong industry connections nearby",
    "Large green campus with extensive research facilities",
    "Well-connected campus with strong international student community",
    "Historic campus with modern labs and study spaces",
]
FACULTY_HIGHLIGHTS = [
    "Faculty with strong research output in the field",
    "Industry-experienced faculty with active consulting backgrounds",
    "Mix of senior researchers and early-career specialists",
    "Faculty known for accessible, mentorship-focused teaching",
    "Strong faculty-to-student ratio for close guidance",
]
CURRICULUM_HIGHLIGHTS = [
    "Project-heavy curriculum with strong industry partnerships",
    "Theory-first curriculum with a strong research track option",
    "Flexible curriculum allowing electives across departments",
    "Curriculum includes a mandatory internship/co-op component",
    "Curriculum regularly updated to match current industry tools",
]

# Recruiter pools by course category, used on the Careers tab (illustrative).
RECRUITER_POOL = {
    "Computing & IT": ["Google", "Microsoft", "Amazon", "IBM", "Accenture", "Infosys", "TCS", "Cisco", "SAP", "Atlassian"],
    "Engineering": ["Siemens", "Bosch", "GE", "Rolls-Royce", "Airbus", "ABB", "Schneider Electric", "Tesla", "Ford", "Arup"],
    "Business & Management": ["McKinsey & Company", "BCG", "Deloitte", "EY", "KPMG", "PwC", "Goldman Sachs", "J.P. Morgan", "Unilever", "Amazon"],
    "Social Sciences & Education": ["UNICEF", "OECD", "Teach For All", "Pearson", "Gallup", "Ipsos", "government agencies", "NGOs & think tanks"],
    "Natural & Life Sciences": ["Pfizer", "Roche", "Novartis", "AstraZeneca", "Bayer", "Thermo Fisher", "national research labs", "environmental agencies"],
    "Media & Design": ["BBC", "Netflix", "WPP", "Publicis", "Adobe", "Canva", "design studios", "newsrooms & broadcasters"],
    "Health Sciences": ["WHO", "hospital networks", "public health agencies", "Johnson & Johnson", "GSK", "health insurers", "research institutes"],
}

# Scholarship name pools — country-specific first, then generic (illustrative).
SCHOLARSHIP_POOL_BY_COUNTRY = {
    "USA": ["Graduate merit assistantship (partial tuition)", "International student merit scholarship"],
    "United Kingdom": ["Chevening Scholarship (external, competitive)", "GREAT Scholarship (selected programs)"],
    "Canada": ["Entrance scholarship for international students", "Graduate funding / TA-ship (program-dependent)"],
    "Australia": ["Destination Australia / university merit award", "International student excellence scholarship"],
    "Germany": ["DAAD scholarship (external, competitive)", "Deutschlandstipendium (merit-based)"],
    "Ireland": ["Government of Ireland International Education Scholarship", "University merit scholarship for international students"],
    "New Zealand": ["NZ International Excellence Award", "University merit scholarship"],
    "France": ["Eiffel Excellence Scholarship (external, competitive)", "University merit grant"],
    "Netherlands": ["Orange Knowledge / Holland Scholarship", "University excellence scholarship"],
    "Singapore": ["Service-obligation tuition grant (selected programs)", "University merit scholarship"],
}
GENERIC_SCHOLARSHIPS = [
    "Early-application merit award (10–25% tuition)",
    "Dean's excellence scholarship for high academic scores",
    "Alumni-referral / regional merit grant",
]
