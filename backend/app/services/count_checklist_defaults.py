"""Typical first-count defaults keyed to reviewed physical items, not recipes.

A suggestion is not a verified pack size, SKU match, or stock unit. Staff use
the package actually present. No g/mL conversion or assumed density.
"""
COUNT_DEFAULT_GROUPS = {
    "weight": (
        "RM-001", "RM-002", "RM-003", "RM-004", "RM-005", "RM-006", "RM-007",
        "RM-008", "RM-009", "RM-010", "RM-011", "RM-012", "RM-013", "RM-014",
        "RM-015", "RM-016", "RM-017", "RM-018", "RM-019", "RM-020", "RM-021",
        "RM-022", "RM-028", "RM-029", "RM-030", "RM-031", "RM-032", "RM-033",
        "RM-034", "RM-035", "RM-036", "RM-037", "RM-038", "RM-039", "RM-040",
        "RM-041", "RM-042", "RM-043", "RM-044", "RM-045", "RM-046", "RM-047",
        "RM-048", "RM-049", "RM-050", "RM-051", "RM-052", "RM-053", "RM-054",
        "RM-055", "RM-056", "RM-057", "RM-058", "RM-059", "RM-060", "RM-061",
        "RM-062", "RM-063", "RM-112", "RM-218", "RM-219", "OBS-D06-02", "OBS-D06-03",
        "M-GAR-01", "M-ONI-01", "M-CHK-01", "SM-CHK-COOK", "M-BEEF-01", "M-PIZ-06", "M-PAS-01",
        "M-PKL-01", "M-PIZ-01", "SM-ROAST-PEPPER", "M-PIZ-02", "M-PIZ-04", "M-PIZ-05", "M-BRD-02",
        "M-RICE-01", "M-RICE-02", "SM-MASH", "SM-BACON", "SM-BOLO", "SM-CARB", "SM-ALF",
        "SM-SHRIMP-OIL", "SM-MARINARA", "S42-01", "SM-MUSH-TOP", "S43-02", "B44-01", "S44-01",
        "S45-01", "S51-01", "S51-02", "S51-03", "S51-04", "S51-05", "S52-01",
        "S53-01", "S56-01", "SM-SQUID-CONTROL", "SM-SQUID-TRIAL", "SM-CAL-COAT", "SM-CAL-MAYO", "SM-CROQ-FILL",
        "SM-NACHO-BEEF", "SM-CHEESE-SAUCE", "SM-NACHO-SALSA", "SM-NACHO-TOP", "SM-MOZZ-DIP", "SM-HONEY-CAL", "SM-WAFFLE-COAT",
        "SM-PARM-CH", "SM-PARM-CRUMB", "SM-PARM-SAUCE", "SM-COCONUT-CH", "SM-COCONUT-SAUCE", "SM-INASAL-CH", "SM-ATSUETE",
        "SM-INASAL-GLAZE", "SM-INASAL-DIP", "SM-FC-MAR", "SM-FC-COOK", "SM-FC-PREDUST", "SM-FC-DRY", "SM-FC-GRAVY",
        "SM-FC-KOREAN", "SM-FC-SOY", "SM-FC-HONEY", "SM-BUFFALO", "SM-WINGS", "SM-SAL-GRAVY", "SM-BRAISED-BEEF",
        "SM-PORK-STEAK", "SM-PORK-GRAVY", "SM-SISIG-PORK", "SM-SISIG-BASE", "SM-LIEMPO", "SM-LIEMPO-GLAZE", "SM-LIEMPO-DIP",
        "SM-BULALO", "SM-PATA", "SM-PATA-DIP", "SM-BANGUS-GRILL", "SM-BANGUS-GLAZE", "SM-SEA-RICE-SAUCE", "SM-SHRIMP-CONC",
        "SM-DORY-PORTION", "SM-SWEET-FISH-SEAS", "SM-SWEET-FISH-DREDGE", "SM-SWEET-SOUR", "SM-FISH-CHIP-SEAS", "SM-FISH-CHIP-PRE", "SM-FISH-CHIP-DRY",
        "SM-TARTAR", "SM-SPANISH-BANGUS", "SM-CAESAR", "SM-CAESAR-CH", "SM-CROUTONS", "SM-GARDEN-DRESS", "SM-OASIS-DRESS",
        "SM-CASHEW", "SM-SAUTE-PEPPER", "SM-BEEF-CONTROL", "SM-CARB-CONTROL", "SM-MAYO-CONTROL", "SM-CAESAR-CONTROL", "SM-GARDEN-CONTROL",
        "SM-MANGO-CONTROL", "SM-FC-GARLIC", "SM-WING-GARPARM", "SM-WING-SALTED-EGG",
    ),
    "pieces": (
        "RM-078", "RM-204", "RM-205", "RM-206", "RM-207", "RM-208", "RM-209",
        "OBS-D06-04", "SM-BRD-LOAF", "SM-BRD-JUN", "SM-BRD-ROLL", "SM-BRD-FULL", "SM-BRD-DINNER", "SM-CAKE-6",
        "SM-CAKE-8", "SM-CAKE-10", "SM-BROWNIE", "SM-LAVA", "SM-GAR-BREAD", "SM-SHANGHAI", "SM-CROQ",
        "SM-MOZZ-STICK", "SM-SAUSAGE-ROLL", "SM-SALISBURY",
    ),
    "pack_ml": (
        "RM-065", "RM-066", "RM-077", "RM-101", "RM-105", "RM-151", "RM-152",
        "RM-153", "RM-154", "RM-155", "RM-156", "RM-158", "RM-159", "RM-160",
        "RM-166", "RM-167", "RM-168", "RM-169", "RM-170", "RM-171", "RM-172",
        "RM-173", "RM-174", "RM-175", "RM-176", "RM-177", "RM-211", "RM-215",
        "OBS-D06-07", "OBS-D06-08",
    ),
    "pack_g": (
        "RM-023", "RM-024", "RM-025", "RM-026", "RM-027", "RM-064", "RM-067",
        "RM-068", "RM-069", "RM-070", "RM-071", "RM-072", "RM-073", "RM-074",
        "RM-075", "RM-076", "RM-079", "RM-080", "RM-081", "RM-082", "RM-083",
        "RM-084", "RM-085", "RM-086", "RM-087", "RM-088", "RM-089", "RM-090",
        "RM-091", "RM-092", "RM-093", "RM-094", "RM-095", "RM-096", "RM-097",
        "RM-098", "RM-099", "RM-100", "RM-102", "RM-103", "RM-104", "RM-106",
        "RM-107", "RM-108", "RM-109", "RM-110", "RM-111", "RM-113", "RM-114",
        "RM-115", "RM-116", "RM-117", "RM-118", "RM-119", "RM-120", "RM-121",
        "RM-122", "RM-123", "RM-124", "RM-125", "RM-126", "RM-127", "RM-128",
        "RM-129", "RM-130", "RM-131", "RM-132", "RM-133", "RM-134", "RM-135",
        "RM-136", "RM-137", "RM-138", "RM-139", "RM-140", "RM-141", "RM-142",
        "RM-143", "RM-144", "RM-145", "RM-146", "RM-147", "RM-148", "RM-149",
        "RM-150", "RM-157", "RM-161", "RM-162", "RM-163", "RM-164", "RM-165",
        "RM-178", "RM-179", "RM-180", "RM-181", "RM-182", "RM-183", "RM-184",
        "RM-185", "RM-186", "RM-187", "RM-188", "RM-189", "RM-190", "RM-191",
        "RM-192", "RM-193", "RM-194", "RM-195", "RM-196", "RM-197", "RM-198",
        "RM-199", "RM-200", "RM-201", "RM-210", "RM-212", "RM-213", "RM-214",
        "RM-217", "RM-220", "RM-221", "OBS-D06-01", "OBS-D06-05", "OBS-D06-06",
    ),
    "label": (
        "RM-216", "OBS-D06-09",
    ),
}
COUNT_DEFAULT_BY_KEY = {
    key: mode for mode, keys in COUNT_DEFAULT_GROUPS.items() for key in keys
}
assert len(COUNT_DEFAULT_BY_KEY) == sum(map(len, COUNT_DEFAULT_GROUPS.values()))
