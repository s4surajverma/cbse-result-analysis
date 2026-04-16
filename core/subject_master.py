"""
Subject Master Data - Ported from core/subject_master.py
"""

CBSE_2025_SUBJECTS = {
    "CLASS_X": {
        "101": "English (Communicative)", "184": "English (Language and Literature)",
        "018": "French", "119": "Sanskrit (Communicative)", "122": "Sanskrit",
        "003": "Urdu Course-A", "303": "Urdu Course-B", "004": "Punjabi",
        "002": "Hindi Course-A", "085": "Hindi Course-B",
        "005": "Bengali", "006": "Tamil", "009": "Marathi", "010": "Gujarati",
        "011": "Manipuri", "017": "Tibetan", "020": "German", "021": "Russian",
        "023": "Persian", "024": "Nepali", "025": "Limboo", "026": "Lepcha",
        "031": "Carnatic Music (Vocal)", "032": "Carnatic Music (Melodic Instruments)",
        "033": "Carnatic Music (Percussion Instruments)",
        "034": "Hindustani Music (Vocal)", "035": "Hindustani Music (Melodic Instruments)",
        "036": "Hindustani Music (Percussion Instruments)",
        "076": "National Cadet Corps (NCC)", "088": "Bhoti",
        "089": "Telugu - Telangana", "092": "Bodo", "093": "Tangkhul",
        "094": "Japanese", "095": "Bhutia", "096": "Spanish",
        "097": "Kashmiri", "098": "Mizo", "099": "Bahasa Melayu",
        "041": "Mathematics Standard", "241": "Mathematics Basic",
        "086": "Science", "087": "Social Science", "064": "Home Science",
        "254": "Elements of Book Keeping & Accountancy",
        "403": "Security", "404": "Automotive",
        "405": "Introduction to Financial Markets",
        "406": "Introduction to Tourism", "407": "Beauty & Wellness",
        "408": "Agriculture", "409": "Food Production",
        "410": "Front Office Operations", "411": "Banking & Insurance",
        "412": "Marketing & Sales", "414": "Apparel", "415": "Multi-Media",
        "416": "Multi Skill Foundation Course", "419": "Data Science",
        "420": "Electronics & Hardware", "421": "Foundation Skill for Sciences",
        "422": "Design Thinking & Innovation", "049": "Painting",
        "413": "Health Care", "154": "Elements of Business",
        "401": "Retail", "165": "Computer Applications",
        "402": "Information Technology", "417": "Artificial Intelligence",
    },
    "CLASS_XII": {
        "001": "English Elective", "301": "English Core",
        "002": "Hindi Elective", "302": "Hindi Core",
        "003": "Urdu Elective", "303": "Urdu Core",
        "022": "Sanskrit Elective", "322": "Sanskrit Core",
        "104": "Punjabi", "105": "Bengali", "106": "Tamil",
        "107": "Telugu", "108": "Sindhi", "109": "Marathi",
        "110": "Gujarati", "111": "Manipuri", "112": "Malayalam",
        "113": "Odia", "114": "Assamese", "115": "Kannada",
        "116": "Arabic", "117": "Tibetan", "118": "French",
        "120": "German", "121": "Russian", "123": "Persian",
        "124": "Nepali", "125": "Limboo", "126": "Lepcha",
        "189": "Telugu Telangana", "192": "Bodo", "193": "Tangkhul",
        "194": "Japanese", "195": "Bhutia", "196": "Spanish",
        "197": "Kashmiri", "198": "Mizo",
        "041": "Mathematics", "241": "Applied Mathematics",
        "042": "Physics", "043": "Chemistry", "044": "Biology",
        "027": "History", "028": "Political Science", "029": "Geography",
        "030": "Economics", "039": "Sociology", "055": "Accountancy",
        "054": "Business Studies", "037": "Psychology",
        "048": "Physical Education", "841": "Yoga",
        "845": "Physical Activity Trainer",
        "066": "Entrepreneurship",
        "031": "Carnatic Music (Vocal)", "032": "Carnatic Music (Melodic Instruments)",
        "033": "Carnatic Music (Percussion Instruments)",
        "034": "Hindustani Music (Vocal)", "035": "Hindustani Music (Melodic Instruments)",
        "036": "Hindustani Music (Percussion Instruments)",
        "821": "Multi-Media", "804": "Automotive", "813": "Health Care",
        "844": "Data Science", "847": "Electronics & Hardware",
        "809": "Food Production", "824": "Office Procedures & Practices",
        "830": "Design", "842": "Early Childhood Care & Education",
        "817": "Typography & Computer Application",
        "833": "Business Administration",
        "805": "Financial Markets Management", "807": "Beauty & Wellness",
        "828": "Medical Diagnostics", "046": "Engineering Graphics",
        "057": "Bharatanatyam - Dance", "058": "Kuchipudi - Dance",
        "059": "Odissi - Dance", "060": "Manipuri - Dance",
        "061": "Kathakali - Dance", "816": "Horticulture",
        "823": "Cost Accounting", "836": "Library & Information Science",
        "074": "Legal Studies", "801": "Retail",
        "076": "National Cadet Corps (NCC)", "811": "Banking",
        "808": "Agriculture", "812": "Marketing",
        "837": "Fashion Studies", "835": "Mass Media Studies",
        "848": "Design Thinking & Innovation", "806": "Tourism",
        "827": "Air-Conditioning & Refrigeration", "831": "Salesmanship",
        "803": "Web Application", "049": "Painting", "050": "Graphics",
        "051": "Sculpture", "052": "Applied Art (Commercial Art)",
        "045": "Biotechnology",
        "073": "Knowledge Tradition & Practices of India",
        "188": "Bhoti", "191": "Kokborok",
        "820": "Electronic Technology",
        "825": "Shorthand (English)", "826": "Shorthand (Hindi)",
        "834": "Food Nutrition & Dietetics",
        "065": "Informatics Practices", "083": "Computer Science",
        "802": "Information Technology", "064": "Home Science",
    },
}


def get_subject_name(class_level, subject_code):
    if class_level not in CBSE_2025_SUBJECTS:
        return "UNKNOWN"
    return CBSE_2025_SUBJECTS[class_level].get(subject_code, "UNKNOWN")


def detect_class_level(subject_codes):
    if not subject_codes:
        return None
    scores = {"CLASS_X": 0, "CLASS_XII": 0}
    for code in subject_codes:
        if code in CBSE_2025_SUBJECTS["CLASS_X"]:
            scores["CLASS_X"] += 1
        if code in CBSE_2025_SUBJECTS["CLASS_XII"]:
            scores["CLASS_XII"] += 1
    if scores["CLASS_X"] > scores["CLASS_XII"]:
        return "CLASS_X"
    elif scores["CLASS_XII"] > scores["CLASS_X"]:
        return "CLASS_XII"
    else:
        x_markers = {"184", "085", "002"}
        xii_markers = {"301", "302", "042", "055", "054"}
        has_x = any(c in x_markers for c in subject_codes)
        has_xii = any(c in xii_markers for c in subject_codes)
        if has_x and not has_xii:
            return "CLASS_X"
        if has_xii and not has_x:
            return "CLASS_XII"
    return None
