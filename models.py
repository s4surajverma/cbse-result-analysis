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
