from sqlalchemy import Column, Integer, String, Text, Float, DateTime, ForeignKey, UniqueConstraint, Boolean
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
from database import Base
from datetime import datetime, timedelta

def get_ist_time():
    return datetime.utcnow() + timedelta(hours=5, minutes=30)


class SchoolInfo(Base):
    __tablename__ = "school_info"

    id = Column(Integer, primary_key=True, default=1)
    kv_name = Column(String(255), default="")
    kv_address = Column(String(500), default="")
    cbse_school_code = Column(String(50), default="")
    affiliation_number = Column(String(50), default="")
    region = Column(String(100), default="")
    state = Column(String(100), default="")
    sector = Column(String(100), default="")
    principal_name = Column(String(255), default="")
    exam_in_charge = Column(String(255), default="")
    multiple_shifts = Column(String(10), default="")
    exam_class_range = Column(String(50), default="")
    session_name = Column(String(50), default="")


class Student(Base):
    __tablename__ = "students_master"

    roll_no = Column(String(50), primary_key=True)
    class_level = Column(String(20), nullable=False)
    name = Column(String(255), default="")
    gender = Column(String(10), default="")
    section = Column(String(5), default="A")
    shift = Column(Integer, default=1)
    stream = Column(String(50), default="")


class ResultData(Base):
    __tablename__ = "result_data"

    class_level = Column(String(20), primary_key=True)
    data_json = Column(Text, nullable=False)
    updated_at = Column(DateTime, default=get_ist_time, onupdate=get_ist_time)


class Teacher(Base):
    __tablename__ = "teachers_master"

    id = Column(Integer, primary_key=True, autoincrement=True)
    emp_code = Column(String(50), unique=True, nullable=False)
    name = Column(String(255), default="")
    designation = Column(String(100), default="")
    assigned_shift = Column(Integer, default=0)


class SubjectTeacherMapping(Base):
    __tablename__ = "subject_teacher_mapping"

    id = Column(Integer, primary_key=True, autoincrement=True)
    class_level = Column(String(20))
    section = Column(String(5))
    shift = Column(Integer)
    subject_code = Column(String(10))
    stream = Column(String(50), default="")
    teacher_id = Column(Integer, ForeignKey("teachers_master.id"))

    __table_args__ = (
        UniqueConstraint("class_level", "section", "shift", "subject_code", "teacher_id"),
    )


class UploadLog(Base):
    __tablename__ = "upload_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    school_name = Column(String(255), nullable=False)
    exam_year = Column(String(50), nullable=False)
    class_level = Column(String(50), nullable=False)
    uploaded_at = Column(DateTime, default=get_ist_time)

class ContactMessage(Base):
    __tablename__ = "contact_messages"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String(255), nullable=False)
    designation = Column(String(255), nullable=False, server_default="")
    vidyalaya_name = Column(String(255), nullable=False, server_default="")
    email = Column(String(255), nullable=False)
    phone = Column(String(50), nullable=True)
    message = Column(Text, nullable=False)
    submitted_at = Column(DateTime, default=get_ist_time)

class MaintenanceSettings(Base):
    __tablename__ = "maintenance_settings"

    id = Column(Integer, primary_key=True, autoincrement=True)
    page_key = Column(String(100), unique=True, nullable=False)
    is_enabled = Column(Boolean, default=False)
    message = Column(Text, nullable=True)
    banner_enabled = Column(Boolean, default=False)
    banner_message = Column(Text, nullable=True)
    scheduled_start = Column(DateTime, nullable=True)
    scheduled_end = Column(DateTime, nullable=True)
    updated_at = Column(DateTime, default=get_ist_time, onupdate=get_ist_time)
    updated_by = Column(String(100), default="Super Admin")

class MaintenanceAuditLog(Base):
    __tablename__ = "maintenance_audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    page_key = Column(String(100), nullable=False)
    action = Column(String(255), nullable=False)
    changed_by = Column(String(100), default="Super Admin")
    timestamp = Column(DateTime, default=get_ist_time)


# ---------------------------------------------------------------------------
# Institutional master data and accounts.
#
# NOTE: No result data, student records or result files are ever stored in
# these tables. Result processing happens on the user's device.
# ---------------------------------------------------------------------------

class Region(Base):
    """A KVS Regional Office."""
    __tablename__ = "regions"

    id = Column(Integer, primary_key=True, autoincrement=True)
    code = Column(String(30), unique=True, nullable=False)
    name = Column(String(120), unique=True, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=get_ist_time)


class KendriyaVidyalaya(Base):
    """
    KV master record.

    ``kv_code`` is the registered KVS KV Code. ``cbse_school_code`` is the
    separate CBSE affiliation/school code printed in gazette files; it is
    optional, maintained by the Superadmin, and is NEVER treated as the KV Code.
    """
    __tablename__ = "kendriya_vidyalayas"

    id = Column(Integer, primary_key=True, autoincrement=True)
    kv_code = Column(String(20), unique=True, nullable=False)
    name = Column(String(255), nullable=False)
    region_id = Column(Integer, ForeignKey("regions.id"), nullable=False, index=True)
    cbse_school_code = Column(String(20), unique=True, nullable=True)
    state = Column(String(100), default="")
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime, default=get_ist_time)
    updated_at = Column(DateTime, default=get_ist_time, onupdate=get_ist_time)

    region = relationship("Region")


class User(Base):
    """KV and Regional Office accounts (Superadmin uses the existing env-based login)."""
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, autoincrement=True)
    role = Column(String(10), nullable=False)            # 'KV' | 'RO'
    status = Column(String(12), nullable=False, default="PENDING")  # PENDING|APPROVED|REJECTED|SUSPENDED
    name = Column(String(150), nullable=False)
    designation = Column(String(150), nullable=False)
    mobile = Column(String(15), nullable=False)
    email = Column(String(254), unique=True, nullable=False, index=True)
    password_hash = Column(String(255), nullable=False)
    auth_version = Column(Integer, nullable=False, default=1)

    # KV accounts: the registered KV (master record) or, if the KV was not yet
    # in the master list, the details supplied for Superadmin verification.
    kv_id = Column(Integer, ForeignKey("kendriya_vidyalayas.id"), nullable=True)
    claimed_kv_name = Column(String(255), default="")
    claimed_kv_code = Column(String(20), default="")

    # RO accounts (and KV accounts, via their KV) belong to a region.
    region_id = Column(Integer, ForeignKey("regions.id"), nullable=True)
    ro_office_unit = Column(String(150), default="")      # e.g. Academic Section
    ro_authorization_ref = Column(String(150), default="")  # e.g. office order / authorisation no.

    rejection_reason = Column(Text, default="")
    created_at = Column(DateTime, default=get_ist_time)
    approved_at = Column(DateTime, nullable=True)
    last_login_at = Column(DateTime, nullable=True)

    kv = relationship("KendriyaVidyalaya")
    region = relationship("Region")


class PasswordReset(Base):
    """
    Password help for an account. ``kind``:
      REQUEST  the user asked for help (shown to the Superadmin)
      TEMP     the Superadmin gave a temporary password that must be changed at the next login
    A row is closed once ``used_at`` is set.
    """
    __tablename__ = "password_resets"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=False, index=True)
    kind = Column(String(10), nullable=False)
    created_at = Column(DateTime, default=get_ist_time)
    used_at = Column(DateTime, nullable=True)


class AccountAuditLog(Base):
    __tablename__ = "account_audit_log"

    id = Column(Integer, primary_key=True, autoincrement=True)
    user_id = Column(Integer, nullable=True)
    action = Column(String(255), nullable=False)
    detail = Column(Text, default="")
    actor = Column(String(100), default="Super Admin")
    timestamp = Column(DateTime, default=get_ist_time)
