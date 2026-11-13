"""Pure registration values; identity collection is not identity verification."""
import re
import unicodedata
from datetime import date

CORE = ("first_name", "middle_name", "last_name", "sex", "dob", "uid", "mobile", "phone", "email")
EXTRA = ("rehab_id_type", "rehab_id_country", "rehab_contact_name", "rehab_contact_relation", "rehab_contact_phone", "rehab_registration_address", "rehab_registration_source", "rehab_registration_note")
FIELDS = (*CORE, *EXTRA)
IDENTITY = ("first_name", "middle_name", "last_name", "sex", "dob", "uid", "rehab_id_type", "rehab_id_country")
SENSITIVE = ("uid", "mobile", "phone", "email", "rehab_contact_phone", "rehab_registration_address")
TYPES = ("身份证", "护照", "出生证明", "其他")
SOURCES = ("人工登记", "院内转入", "历史补录")


def identity_number(value):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", str(value or ""))).upper()


def phone_key(value):
    return re.sub(r"\D", "", unicodedata.normalize("NFKC", str(value or "")))


def masked(value, field):
    if not value:
        return ""
    value = str(value)
    if field == "email":
        local, _, domain = value.partition("@")
        return local[:1] + "***@" + domain if domain else "***"
    if field == "rehab_registration_address":
        return "已登记（已隐藏）"
    return "***" + value[-4:] if len(value) > 4 else "***"


def age(dob, today):
    if not dob:
        return None
    born = date.fromisoformat(str(dob)); current = date.fromisoformat(str(today))
    return current.year - born.year - ((current.month,current.day) < (born.month,born.day))
