import pandas as pd
from openpyxl.styles import Font, PatternFill, Alignment, Border, Side, numbers
from openpyxl.utils import get_column_letter, column_index_from_string, range_boundaries

from core.excel_print import finish_workbook
from core.report_settings import keep_sheets
from core.school_pdf import pdf_bytes
from core.subject_master import get_subject_name, detect_class_level
import contextlib
import datetime
import io
import os




# ─── Shared Style Constants ──────────────────────────────────────────────

# Color palette
NAVY       = "1F3864"   # Dark navy for title backgrounds
DARK_BLUE  = "2E75B6"   # Primary header
MID_BLUE   = "5B9BD5"   # Sub-header
LIGHT_BLUE = "D6E4F0"   # Banding light
PALE_BLUE  = "EDF2F9"   # Alternate banding
WHITE      = "FFFFFF"
BLACK      = "000000"
GREY_BG    = "F2F2F2"   # Alternate row fill

# Fonts
TITLE_FONT      = Font(size=13, bold=True, color=WHITE, name="Calibri")
SUB_TITLE_FONT  = Font(size=11, bold=True, color=NAVY, name="Calibri")
HEADER_FONT     = Font(size=10, bold=True, color=WHITE, name="Calibri")
SUB_HEADER_FONT = Font(size=9, bold=True, color=BLACK, name="Calibri")
DATA_FONT       = Font(size=10, color=BLACK, name="Calibri")
DATA_BOLD_FONT  = Font(size=10, bold=True, color=BLACK, name="Calibri")
LINK_FONT       = Font(size=10, color="0563C1", underline="single", name="Calibri")

# Fills
TITLE_FILL      = PatternFill(start_color=NAVY, end_color=NAVY, fill_type="solid")
HEADER_FILL     = PatternFill(start_color=DARK_BLUE, end_color=DARK_BLUE, fill_type="solid")
SUB_HEADER_FILL = PatternFill(start_color=LIGHT_BLUE, end_color=LIGHT_BLUE, fill_type="solid")
ALT_ROW_FILL    = PatternFill(start_color=PALE_BLUE, end_color=PALE_BLUE, fill_type="solid")
NO_FILL         = PatternFill(fill_type=None)
MAIN_ROW_FILL   = PatternFill(start_color="E2EFDA", end_color="E2EFDA", fill_type="solid") # Light green for Total/main rows



# Alignment
CENTER     = Alignment(horizontal="center", vertical="center", wrap_text=True)
LEFT_ALIGN = Alignment(horizontal="left", vertical="center", wrap_text=True)
RIGHT_ALIGN = Alignment(horizontal="right", vertical="center")

# Borders
THIN_SIDE   = Side(style="thin", color=BLACK)
MEDIUM_SIDE = Side(style="medium", color=BLACK)
THIN_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)
HEADER_BORDER = Border(left=THIN_SIDE, right=THIN_SIDE, top=THIN_SIDE, bottom=THIN_SIDE)


# ─── Utility Helpers ─────────────────────────────────────────────────────

def _auto_fit_columns(ws, min_width=8, max_width=45, padding=3):
    """Auto-fit all columns based on content length."""
    for col in ws.columns:
        col_letter = get_column_letter(col[0].column)
        max_len = 0
        for cell in col:
            if cell.value is not None:
                # For merged cells, check if cell is in merged range
                val_str = str(cell.value)
                # Handle multi-line by taking longest line
                lines = val_str.split('\n')
                max_line = max(len(l) for l in lines) if lines else 0
                max_len = max(max_len, max_line)
        width = min(max(max_len + padding, min_width), max_width)
        ws.column_dimensions[col_letter].width = width

def _apply_number_format(cell, value, is_percentage=False):
    """
    Applies number format based on value type.
    - Integer/Whole number -> '0'
    - Decimal -> '0.00'
    If is_percentage is True, formats as '0"%"' or '0.00"%"'. Note that this assumes the value is already 0-100 scale.
    """
    try:
        val_float = float(value)
        if val_float.is_integer():
            cell.number_format = '0"%"' if is_percentage else '0'
        else:
            cell.number_format = '0.00"%"' if is_percentage else '0.00'
    except (ValueError, TypeError):
        pass # Keep default or existing format


def _style_data_rows(ws, start_row, end_row, start_col, end_col, bold_first_col=True):
    """Apply consistent data row styling with borders and alternate banding."""
    for row_idx in range(start_row, end_row + 1):
        is_alt = (row_idx - start_row) % 2 == 1
        for col_idx in range(start_col, end_col + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            cell.border = THIN_BORDER
            cell.font = DATA_FONT
            cell.alignment = CENTER if col_idx > 1 else LEFT_ALIGN
            if is_alt:
                cell.fill = ALT_ROW_FILL
        # Bold the first column (row labels)
        if bold_first_col:
            ws.cell(row=row_idx, column=start_col).font = DATA_BOLD_FONT





def style_range_border(ws, start_row, start_col, end_row, end_col_idx, border=THIN_BORDER):
    """
    Applies border to a range of cells (important for merged cells).
    start_col, end_col_idx can be letters or integers.
    """
    # Convert letters to 1-based index if needed
    if isinstance(start_col, str): start_col = column_index_from_string(start_col)
    if isinstance(end_col_idx, str): end_col_idx = column_index_from_string(end_col_idx)
    
    for r in range(start_row, end_row + 1):
        for c in range(start_col, end_col_idx + 1):
            ws.cell(row=r, column=c).border = border

def _write_title_row(ws, title, last_col, row=1):
    """Write a full-width title row with navy background."""
    ws.merge_cells(f'A{row}:{last_col}{row}')
    cell = ws[f'A{row}']
    cell.value = title
    cell.font = TITLE_FONT
    cell.fill = TITLE_FILL
    cell.alignment = CENTER
    # Apply border to entire merged range
    style_range_border(ws, row, 'A', row, last_col, THIN_BORDER)
    ws.row_dimensions[row].height = 30

def _write_subtitle_row(ws, class_label, last_col, row=2, exam_year=""):

    """
    Writes the standard subtitle row: "Class | Year Session"
    """
    ws.merge_cells(f'A{row}:{last_col}{row}')
    cell = ws[f'A{row}']
    
    session = str(exam_year).replace(" ", "") if exam_year else ""
    session_text = f" | Year {session}" if session else ""
    
    cell.value = f"{class_label}{session_text}"
    
    cell.font = SUB_TITLE_FONT
    cell.alignment = CENTER
    cell.fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
    
    # Apply border
    style_range_border(ws, row, 'A', row, last_col, THIN_BORDER)
    
    ws.row_dimensions[row].height = 22


# ─── Student DataFrame Creator ───────────────────────────────────────────

def _create_formatted_student_df(students, main_class):
    """
    Creates a DataFrame using Reference Slot Layout (Subject 1, Subject 2...).
    Matches GUI 'Student Performance List'.
    """
    if not students:
        return pd.DataFrame()

    # 1. Determine Max Subjects to set number of slots
    max_subs = 0
    for s in students:
        cnt = len(s.get('subjects', []))
        if cnt > max_subs: max_subs = cnt
    
    # Ensure at least 5 slots (standard) or 6
    if max_subs < 5: max_subs = 5
    
    rows = []
    
    for student in students:
        row = {
            'Roll No': student.get('roll_no'),
            'Name': student.get('name'),
            'Gender': student.get('gender'),
            'Status': student.get('result_status')
        }
        if "XII" in str(main_class):
             row['Stream'] = student.get('stream', '')
        
        # Get subjects and sort by code
        subjects = student.get('subjects', [])
        # Sort by subject code to ensure consistent ordering across slots
        subjects.sort(key=lambda x: str(x.get('subject_code', '999')))
        
        # Fill Slots
        for i in range(max_subs):
            # 1-based index for display
            idx = i + 1
            col_sub = f"Subject {idx}" # Header will be this
            col_mrk = f"Marks_{idx}"    # Will rename to Marks
            col_grd = f"Grade_{idx}"    # Will rename to Grade
            
            if i < len(subjects):
                sub = subjects[i]
                code = sub.get('subject_code')
                name = get_subject_name(main_class, code)
                # Value is "Name (Code)"
                row[col_sub] = f"{name} ({code})"
                row[col_mrk] = sub.get('marks')
                row[col_grd] = sub.get('grade')
            else:
                row[col_sub] = ""
                row[col_mrk] = ""
                row[col_grd] = ""
        
        # Dynamically append metrics based on injected export_modes per dropdown calculation mode
        export_modes = student.get('export_modes', {})
        if export_modes:
            for mode_label, metrics in export_modes.items():
                row[f'[{mode_label}] Total Marks'] = metrics.get('total', 0)
                
                pct = metrics.get('pct', 0)
                row[f'[{mode_label}] Percentage'] = pct / 100.0 if pct > 1.0 else pct
                
                row[f'[{mode_label}] Rank'] = metrics.get('rank', '')
        else:
            # Fallback
            total = student.get('total_marks', 0)
            pct = student.get('percentage', 0)
            if (not pct or pct == 0) and total > 0: pct = (total / 500) * 100
                
            row['[Main 5 Subjects] Total Marks'] = total
            row['[Main 5 Subjects] Percentage'] = pct / 100.0 if pct > 1.0 else pct
            row['[Main 5 Subjects] Rank'] = student.get('rank', '')

        # Absent and UFM candidates have no result: leave total, percentage and rank blank
        if str(student.get('result_status', '')).upper() in ('ABSENT', 'ABST', 'AB', 'UFM'):
            for k in row:
                if k.startswith('['):
                    row[k] = ""

        rows.append(row)
        
    # Define Column Order
    base_cols = ['Roll No', 'Name', 'Gender', 'Status']
    if "XII" in str(main_class):
        base_cols.insert(2, 'Stream') # Insert Stream after Name
        
    dyn_cols = []
    for i in range(max_subs):
        idx = i + 1
        dyn_cols.extend([f"Subject {idx}", f"Marks_{idx}", f"Grade_{idx}"])
        
    end_cols = []
    if rows:
        # Dynamically determine the metrics columns from the first constructed row
        test_row = rows[0]
        # We know any key starting with `[` and ending in `Total Marks`, `Percentage`, or `Rank` is a metric column
        # To preserve order, let's look at the students[0]['export_modes'] insertion order:
        if isinstance(students, list) and len(students) > 0 and 'export_modes' in students[0]:
            for mode_label in students[0]['export_modes'].keys():
                end_cols.extend([f'[{mode_label}] Total Marks', f'[{mode_label}] Percentage', f'[{mode_label}] Rank'])
        else:
            end_cols.extend(['[Main 5 Subjects] Total Marks', '[Main 5 Subjects] Percentage', '[Main 5 Subjects] Rank'])
            
    final_cols = base_cols + dyn_cols + end_cols
    df = pd.DataFrame(rows)
    
    # Ensure all cols exist
    for c in final_cols:
        if c not in df.columns: df[c] = ""
        
    return df[final_cols]


def _create_topper_df(students, main_class=None, num_slots=6, criteria='A1'):
    """
    Creates a formatted DataFrame for A1/90+ students with fixed subject slots.
    Structure: Roll No, Name, Section, Stream, Gender, Tot Sub, 
               Sub1, Gr1, Mrk1 ... SubN, GrN, MrkN, Total, %
    """
    if not students:
        return pd.DataFrame()
        
    rows = []
    for s in students:
        subjects = s.get('subjects', [])
        
        # Split target vs non-target
        if criteria == '90':
            target_subs = subjects
            non_target = []
        else:
            target_subs = [sub for sub in subjects if sub.get('grade') == 'A1']
            non_target = [sub for sub in subjects if sub.get('grade') != 'A1']
        
        # Build slots
        slots = [None] * num_slots
        for i in range(min(num_slots - 1, len(target_subs))):
            slots[i] = target_subs[i]
            
        # Logic for last slot depends on num_slots:
        # If 6 slots (All Subjects), we might show non-target in last slot
        # If 5 slots (Main/Best 5), we expect strict target, so just fill up
        
        if num_slots == 6:
            if non_target:
                slots[5] = non_target[0]
            elif len(target_subs) > 5:
                slots[5] = target_subs[5]
        else:
            # strictly fill from target_subs
            if len(target_subs) >= num_slots:
                slots[num_slots - 1] = target_subs[num_slots - 1]
            
        row = {
            "Roll No": s.get('roll_no'),
            "Name": s.get('name'),
            "Section": s.get('section') or "A",
            "Stream": s.get('stream'),
            "Gender": s.get('gender')
        }
        
        for i, slot in enumerate(slots, 1):
            # Align with Slot Layout: Subject i, Marks_i, Grade_i
            # Keys must match the cols generation below
            p = f"_{i}"
            col_sub = f"Subject {i}"
            col_mrk = f"Marks_{i}"
            col_grd = f"Grade_{i}"
            
            if slot:
                row[col_sub] = slot.get('name', '')
                row[col_grd] = slot.get('grade', '')
                row[col_mrk] = slot.get('marks', '')
            else:
                row[col_sub] = ""
                row[col_grd] = ""
                row[col_mrk] = ""
                
        row["Total"] = s.get('total_marks')
        
        # Percentage Logic: Store as float
        pct = s.get('percentage', 0)
        if pct > 1.0:
            row["%"] = pct / 100.0
        else:
            row["%"] = pct
        rows.append(row)
        
    cols = ["Roll No", "Name", "Section", "Stream", "Gender"]
    
    # Remove Stream for Class X
    if main_class and "X" in main_class and "XII" not in main_class:
        if "Stream" in cols: cols.remove("Stream")
        
    for i in range(1, num_slots + 1):
        # Order: Subject, Marks, Grade (to match _style_detail_sheet detection)
        cols.extend([f"Subject {i}", f"Marks_{i}", f"Grade_{i}"])
    cols.extend(["Total", "%"])
    
    df = pd.DataFrame(rows)
    # Ensure all cols exist
    for c in cols:
        if c not in df.columns: df[c] = ""
        
    return df[cols]


# ─── Style Student / Topper Detail Sheets ────────────────────────────────

def _style_detail_sheet(ws, title, num_cols, class_label, exam_year="", school_name=""):

    """
    Apply professional styling with 2-Tier Header for Subject Slots.
    Row 1: Main Title
    Row 2: Subtitle (Class | Year)
    Row 3: Spacer
    Row 4: Super Headers (Subject 1, Subject 2...)
    Row 5: Sub Headers (Subject | Marks | Grade)
    """
    last_col = get_column_letter(num_cols)
    
    # 1. Insert Title Row (Row 1)
    ws.insert_rows(1)
    _write_title_row(ws, title, last_col, row=1)
    
    # 2. Insert Subtitle Row (Row 2)
    ws.insert_rows(2)
    _write_subtitle_row(ws, class_label, last_col, row=2, exam_year=exam_year)
    
    # 3. Insert Spacer Row (Row 3)
    ws.insert_rows(3)
    ws.row_dimensions[3].height = 6
    
    # 4. Super-Header Row is now Row 4
    # Original headers are now at Row 5
    ws.insert_rows(4)
    
    # Process Headers
    current_col = 1
    
    # Define style for Header Rows
    def style_header_cell(cell, fill=HEADER_FILL, font=HEADER_FONT):
        cell.fill = fill
        cell.font = font
        cell.alignment = CENTER
        cell.border = HEADER_BORDER

    while current_col <= num_cols:
        # Get the original header from Row 5
        h_cell = ws.cell(row=5, column=current_col)
        h_val = str(h_cell.value) if h_cell.value else ""
        
        # Check if this identifies a Subject Group (e.g. "Subject 1")
        is_subject_slot = False
        is_mode_slot = False
        mode_name = ""
        
        if h_val.startswith("Subject ") and h_val.split(" ")[-1].isdigit():
            if current_col + 2 <= num_cols:
                 next_1 = str(ws.cell(row=5, column=current_col+1).value)
                 next_2 = str(ws.cell(row=5, column=current_col+2).value)
                 if "Marks" in next_1 and "Grade" in next_2:
                     is_subject_slot = True
                     
        elif h_val.startswith("[") and "] " in h_val and "Total Marks" in h_val:
            if current_col + 2 <= num_cols:
                 next_1 = str(ws.cell(row=5, column=current_col+1).value)
                 next_2 = str(ws.cell(row=5, column=current_col+2).value)
                 extracted_mode = h_val.split("] ")[0][1:]
                 if f"[{extracted_mode}] Percentage" in next_1 and (f"[{extracted_mode}] PI" in next_2 or f"[{extracted_mode}] Rank" in next_2):
                     is_mode_slot = True
                     mode_name = extracted_mode
        
        if is_subject_slot or is_mode_slot:
            # === MERGE GROUP ===
            ws.merge_cells(start_row=4, start_column=current_col, end_row=4, end_column=current_col+2)
            
            # Apply Style to Super Header
            super_cell = ws.cell(row=4, column=current_col)
            super_cell.value = h_val if is_subject_slot else mode_name
            style_header_cell(super_cell)
            style_range_border(ws, 4, current_col, 4, current_col + 2, HEADER_BORDER)

            # Sub Headers: Rename
            sub1 = ws.cell(row=5, column=current_col)
            sub1.value = "Subject" if is_subject_slot else "Total Marks"
            style_header_cell(sub1, fill=SUB_HEADER_FILL, font=SUB_HEADER_FONT)
            
            sub2 = ws.cell(row=5, column=current_col+1)
            sub2.value = "Marks" if is_subject_slot else "Percentage"
            style_header_cell(sub2, fill=SUB_HEADER_FILL, font=SUB_HEADER_FONT)
            
            sub3 = ws.cell(row=5, column=current_col+2)
            sub3.value = "Grade" if is_subject_slot else "Rank"
            style_header_cell(sub3, fill=SUB_HEADER_FILL, font=SUB_HEADER_FONT)
            
            current_col += 3
            
        else:
            # === SINGLE COLUMN ===
            # Merge Row 4 and Row 5 Vertically
            ws.merge_cells(start_row=4, start_column=current_col, end_row=5, end_column=current_col)
            
            # Apply formatting
            c1 = ws.cell(row=4, column=current_col)
            c1.value = h_val
            style_header_cell(c1)
            
            c2 = ws.cell(row=5, column=current_col)
            style_header_cell(c2)
            
            # Border for Vertically Merged
            style_range_border(ws, 4, current_col, 5, current_col, HEADER_BORDER)
            
            current_col += 1

    # Style Data Rows (Start at Row 6)
    data_start_row = 6
    ws.freeze_panes = "A6"
         
    max_row = ws.max_row
    
    if max_row >= data_start_row:
        _style_data_rows(ws, data_start_row, max_row, 1, num_cols, bold_first_col=False)
        
        # Format Percentage columns (all of them)
        pct_col_indices = []
        for col in range(1, num_cols + 1):
             val_r5 = str(ws.cell(row=5, column=col).value) 
             val_r4 = str(ws.cell(row=4, column=col).value)
             
             if "Percentage" in val_r5 or val_r5 == "%" or "Percentage" in val_r4 or val_r4 == "%":
                 pct_col_indices.append(col)
                 
        if pct_col_indices:
            for r in range(data_start_row, max_row + 1):
                for pct_col_idx in pct_col_indices:
                    cell = ws.cell(row=r, column=pct_col_idx)
                    try:
                        val = cell.value
                        if val is not None:
                             v_100 = float(val) * 100
                             if abs(v_100 - round(v_100)) < 1e-9:
                                 cell.number_format = '0%'
                             else:
                                 cell.number_format = '0.00%'
                        else:
                             cell.number_format = '0.00%'
                    except:
                         cell.number_format = '0.00%'

    # Freeze header removed (handled above)

    
    # Auto-fit (might need tweak for double header)
    _auto_fit_columns(ws, min_width=6, max_width=40)
    
    # Adjust widths for standard cols
    ws.column_dimensions['B'].width = 25 # Name
    # Adjust Subject/Mark/Grade widths
    # But checking col headers is tricky after merge.
    # Just generic width set:
    # Subject columns start at 5, then every 3 cols (5, 8, 11...)
    # Trust auto-fit or specific override


# ─── Summary Sheet Creator (School, Stream) ──────────────────────────────

# ─── Summary Sheet Creator (School, Stream) ──────────────────────────────

def _create_formatted_summary_sheet(workbook, sheet_name, title, rows_data, class_label, exam_year="", school_name="", format_version="2025"):

    """
    Creates a professional formatted summary sheet.
    rows_data: List of dicts with keys: label, registered, absent, appeared, passed, comp, fail,
               pass_percentage, pass_incl_comp_percentage, average_pi, avg_pct, buckets, grades
    class_label: e.g. "Class X" or "Combined"
    """
    ws = workbook.create_sheet(sheet_name)
    
    grade_order = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]  # Standard for all formats (KVS clarification F.No. 11311/2024-25)
    num_grades = len(grade_order)
    total_cols = 17 + num_grades  # A-Q is 17 columns
    LAST_COL = get_column_letter(total_cols)

    # ── Row 1: Title ──
    _write_title_row(ws, title, LAST_COL, row=1)

    # ── Row 2: Subtitle (Class | Year) ──
    _write_subtitle_row(ws, class_label, LAST_COL, row=2, exam_year=exam_year)

    # ── Row 3: Spacer ──
    ws.row_dimensions[3].height = 6

    # ── Row 4–5: Column Headers (merged) ──
    header_groups = [
        ('A4:A5', 'Class/Stream' if 'Stream' in sheet_name else 'B/G'),
        ('B4:G4', 'No. of students'),
        ('H4:H5', 'Pass %'),
        ('I4:I5', 'Pass %\nincl. Comp'),
        ('J4:J5', 'P.I.'),
        ('K4:K5', 'Avg. %'),
        ('L4:Q4', 'Number of students securing\nMarks % between'),
        (f'R4:{LAST_COL}4', 'Number of Grades'),
    ]

    from openpyxl.utils.cell import range_boundaries

    for merge_range, text in header_groups:
        ws.merge_cells(merge_range)
        cell = ws[merge_range.split(':')[0]]
        cell.value = text
        min_col, min_row, max_col, max_row = range_boundaries(merge_range)
        style_range_border(ws, min_row, min_col, max_row, max_col, THIN_BORDER)

    # Row 5 sub-headers
    sub_headers = {
        'B5': 'Regd', 'C5': 'Abst', 'D5': 'App', 'E5': 'Pass', 'F5': 'Comp', 'G5': 'E.R.',
        'L5': '90% &\nabove', 'M5': '75 to\n89.9%', 'N5': '60 to\n74.9%',
        'O5': '45 to\n59.9%', 'P5': '33 to\n44.9%', 'Q5': '< 33%'
    }
    for i, g in enumerate(grade_order):
        col_letter = get_column_letter(18 + i)
        sub_headers[f'{col_letter}5'] = g

    for cell_ref, text in sub_headers.items():
        ws[cell_ref] = text

    # Style header rows 4–5
    for row_idx in [4, 5]:
        for col_idx in range(1, total_cols + 1):
            cell = ws.cell(row=row_idx, column=col_idx)
            if row_idx == 4:
                cell.fill = HEADER_FILL
                cell.font = HEADER_FONT
            else:
                cell.fill = SUB_HEADER_FILL
                cell.font = SUB_HEADER_FONT
            cell.alignment = CENTER
            cell.border = THIN_BORDER

    ws.row_dimensions[4].height = 32
    ws.row_dimensions[5].height = 32

    # ── Data Rows ──
    current_row = 6
    ws.freeze_panes = "A6"

    for i, item in enumerate(rows_data):
        buckets = item.get('buckets', {})
        grades  = item.get('grades', {})
        label_lower = item.get('label', '').lower()
        if not label_lower:
            # Spacer row
            ws.row_dimensions[current_row].height = 6
            current_row += 1
            continue

        is_total = 'total' in label_lower
        is_alt   = i % 2 == 1

        if is_total:
            row_fill = TITLE_FILL
            row_font = TITLE_FONT
        else:
            row_fill = ALT_ROW_FILL if is_alt else NO_FILL
            row_font = DATA_FONT

        appeared_val    = item.get('appeared', 0)
        absent_val      = item.get('absent', 0)
        registered_val  = item.get('registered', appeared_val + absent_val)

        data_cells = {
            'A': item.get('label', ''),
            'B': registered_val,
            'C': absent_val,
            'D': appeared_val,
            'E': item.get('passed', 0),
            'F': item.get('comp', 0),
            'G': item.get('fail', 0),
        }

        for col_letter, val in data_cells.items():
            cell = ws[f"{col_letter}{current_row}"]
            cell.value = val
            cell.font = row_font
            cell.alignment = CENTER if col_letter != 'A' else LEFT_ALIGN
            cell.border = THIN_BORDER
            if row_fill != NO_FILL:
                cell.fill = row_fill

        # Pass % (column H)
        cell_h = ws[f"H{current_row}"]
        try: cell_h.value = float(item.get('pass_percentage', 0))
        except: cell_h.value = 0.0
        _apply_number_format(cell_h, cell_h.value, is_percentage=True)
        cell_h.font = row_font; cell_h.alignment = CENTER; cell_h.border = THIN_BORDER
        if row_fill != NO_FILL: cell_h.fill = row_fill

        # Pass % incl. Comp (I), P.I. (J), Avg. % of appeared students (K)
        for col_letter, key, is_pct in (('I', 'pass_incl_comp_percentage', True), ('J', 'average_pi', False),
                                        ('K', 'avg_pct', True)):
            cell = ws[f"{col_letter}{current_row}"]
            cell.value = float(item.get(key, 0) or 0)
            _apply_number_format(cell, cell.value, is_percentage=is_pct)
            cell.font = row_font; cell.alignment = CENTER; cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill

        # Marks Buckets (L-Q, columns 12-17)
        bucket_map = ['90-100', '75-89.9', '60-74.9', '45-59.9', '33-44.9', '< 33']
        for j, bk in enumerate(bucket_map):
            cell = ws.cell(row=current_row, column=12 + j)
            cell.value = buckets.get(bk, 0)
            cell.font = row_font; cell.alignment = CENTER; cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill

        # Grades (R-...)
        for j, g in enumerate(grade_order):
            cell = ws.cell(row=current_row, column=18 + j)
            cell.value = grades.get(g, 0)
            cell.font = row_font; cell.alignment = CENTER; cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill

        current_row += 1

    # ── Column Widths ──
    ws.column_dimensions['A'].width = 22
    for col_idx in range(2, 12):   # B–K (Regd, Abst, App, Pass, Comp, ER, Pass%, Pass% incl. Comp, PI, Avg%)
        ws.column_dimensions[get_column_letter(col_idx)].width = 10
    for col_idx in range(12, 18):  # L–Q Marks bucket cols
        ws.column_dimensions[get_column_letter(col_idx)].width = 10
    for col_idx in range(18, total_cols + 1):  # Grade cols
        ws.column_dimensions[get_column_letter(col_idx)].width = 6

    # Freeze panes set to A6 above





# ─── Teacher Analysis Sheets ─────────────────────────────────────────────

def _write_teacher_detailed_sheet(workbook, teacher_data, class_label, sheet_suffix="", format_version="2025"):
    """
    Creates two sheets per export:
      • "Teacher-Subject Analysis"  — one row per (teacher, subject, category)
      • "Teacher-Section Analysis"  — one row per (teacher, section, category)

    Uses the structure produced by aggregate_teacher_data:
        teacher_data[tid] = {
            'name', 'designation', 'emp_code',
            'subjects': { sub_code: { subject_name, Boys, Girls, Total } },
            'sections': { section_name: { Boys, Girls, Total } },
        }
    Stat keys per category: registered, absent, appeared, passed, comp, fail,
                             pass_percentage, pi, max_marks, min_marks, avg_marks,
                             buckets {'90-100'…'< 33'}, grades {'A1'…'E'}
    """
    if not teacher_data:
        return

    BUCKET_KEYS = ["90-100", "75-89.9", "60-74.9", "45-59.9", "33-44.9", "< 33"]
    GRADE_KEYS  = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]  # Standard for all formats (KVS clarification F.No. 11311/2024-25)
    CATEGORIES  = [("Boys", "Boys"), ("Girls", "Girls"), ("Total", "Total")]

    sorted_tids = sorted(teacher_data.keys(), key=lambda t: teacher_data[t]["name"])

    # ── Helper: write one analysis sheet ─────────────────────────────────
    def _write_sheet(ws, title_text, context_headers, rows):
        """
        context_headers: list of (label, width) — leading columns before stats.
        rows: list of dicts with keys matching context header labels + stat keys.
        """
        STAT_HEADERS = [
            ("REG", 6), ("ABST", 6), ("APP", 6),
            ("PASS", 6), ("COMP", 6), ("FAIL", 6),
            ("PASS%", 8), ("P.I.", 7),
        ]
        BUCKET_HEADERS = [(b, 7) for b in BUCKET_KEYS]
        GRADE_HEADERS  = [(g, 5) for g in GRADE_KEYS]

        all_headers = context_headers + [("Category", 10)] + STAT_HEADERS + BUCKET_HEADERS + GRADE_HEADERS
        total_cols  = len(all_headers)
        last_col    = get_column_letter(total_cols)

        # Title / subtitle
        _write_title_row(ws, title_text, last_col, row=1)
        _write_subtitle_row(ws, class_label, last_col, row=2)
        ws.row_dimensions[3].height = 6

        # Calculate indices for super headers
        ctx_count = len(context_headers)
        stats_start = ctx_count + 1 + 1 # +1 for Category, +1 for 1-based indexing
        buckets_start = stats_start + len(STAT_HEADERS)
        grades_start = buckets_start + len(BUCKET_HEADERS)

        # 1. Context, Category, and Stats -> merge rows 4 & 5
        col_idx = 1
        for hdr, width in context_headers + [("Category", 10)] + STAT_HEADERS:
            ws.merge_cells(start_row=4, start_column=col_idx, end_row=5, end_column=col_idx)
            cell = ws.cell(row=4, column=col_idx, value=hdr)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = CENTER
            style_range_border(ws, 4, col_idx, 5, col_idx, HEADER_BORDER)
            ws.column_dimensions[get_column_letter(col_idx)].width = width
            col_idx += 1

        # 2. Buckets Super Header
        end_bucket_col = buckets_start + len(BUCKET_HEADERS) - 1
        ws.merge_cells(start_row=4, start_column=buckets_start, end_row=4, end_column=end_bucket_col)
        b_cell = ws.cell(row=4, column=buckets_start, value="Number of students securing Marks % between")
        b_cell.fill = HEADER_FILL
        b_cell.font = HEADER_FONT
        b_cell.alignment = CENTER
        style_range_border(ws, 4, buckets_start, 4, end_bucket_col, HEADER_BORDER)

        # 3. Grades Super Header
        end_grade_col = grades_start + len(GRADE_HEADERS) - 1
        ws.merge_cells(start_row=4, start_column=grades_start, end_row=4, end_column=end_grade_col)
        g_cell = ws.cell(row=4, column=grades_start, value="Number of Grades")
        g_cell.fill = HEADER_FILL
        g_cell.font = HEADER_FONT
        g_cell.alignment = CENTER
        style_range_border(ws, 4, grades_start, 4, end_grade_col, HEADER_BORDER)

        # 4. Fill Row 5 for Buckets and Grades
        col_idx = buckets_start
        for hdr, width in BUCKET_HEADERS + GRADE_HEADERS:
            cell = ws.cell(row=5, column=col_idx, value=hdr)
            cell.fill = SUB_HEADER_FILL
            cell.font = SUB_HEADER_FONT
            cell.alignment = CENTER
            cell.border = HEADER_BORDER
            ws.column_dimensions[get_column_letter(col_idx)].width = width
            col_idx += 1

        ws.row_dimensions[4].height = 25
        ws.row_dimensions[5].height = 20
        ws.freeze_panes = "A6"

        # Data rows (starting row 6)
        row_num = 6
        for i, rd in enumerate(rows):
            is_total = rd.get("Category") == "Total"
            is_alt   = (row_num - 5) % 6 in (3, 4, 5)   # shade each Total group
            row_fill = MAIN_ROW_FILL if is_total else (ALT_ROW_FILL if is_alt else NO_FILL)
            row_font = DATA_BOLD_FONT if is_total else DATA_FONT

            col_idx = 1
            for hdr, _ in all_headers:
                val  = rd.get(hdr, "")
                cell = ws.cell(row=row_num, column=col_idx, value=val)
                cell.font      = row_font
                cell.alignment = CENTER if col_idx > 1 else LEFT_ALIGN
                cell.border    = THIN_BORDER
                if row_fill != NO_FILL:
                    cell.fill = row_fill
                if hdr in ("PASS%", "P.I."):
                    _apply_number_format(cell, val, is_percentage=(hdr == "PASS%"))
                col_idx += 1

            row_num += 1

    # ── Build subject-wise rows ───────────────────────────────────────────
    subject_rows = []
    for tid in sorted_tids:
        t = teacher_data[tid]
        t_name = t["name"]
        desig  = t.get("designation", "")

        for sub_code in sorted(t.get("subjects", {}).keys()):
            sub_data = t["subjects"][sub_code]
            sub_label = f"{sub_data.get('subject_name', sub_code)} ({sub_code})"

            for cat_label, cat_key in CATEGORIES:
                s = sub_data.get(cat_key, {})
                buckets = s.get("buckets", {})
                grades  = s.get("grades", {})
                row = {
                    "Teacher":     t_name,
                    "Designation": desig,
                    "Subject":     sub_label,
                    "Category":    cat_label,
                    "REG":  s.get("registered", 0),
                    "ABST": s.get("absent", 0),
                    "APP":  s.get("appeared", 0),
                    "PASS": s.get("passed", 0),
                    "COMP": s.get("comp", 0),
                    "FAIL": s.get("fail", 0),
                    "PASS%": s.get("pass_percentage", 0.0),
                    "P.I.":  s.get("pi", 0.0),
                }
                for bk in BUCKET_KEYS:
                    row[bk] = buckets.get(bk, 0)
                for g in GRADE_KEYS:
                    row[g] = grades.get(g, 0)
                subject_rows.append(row)

    # ── Build section-wise rows ───────────────────────────────────────────
    section_rows = []
    for tid in sorted_tids:
        t = teacher_data[tid]
        t_name = t["name"]
        desig  = t.get("designation", "")

        for sec_name in sorted(t.get("sections", {}).keys()):
            sec_data = t["sections"][sec_name]

            for cat_label, cat_key in CATEGORIES:
                s = sec_data.get(cat_key, {})
                row = {
                    "Teacher":     t_name,
                    "Designation": desig,
                    "Section":     sec_name,
                    "Category":    cat_label,
                    "REG":  s.get("registered", 0),
                    "ABST": s.get("absent", 0),
                    "APP":  s.get("appeared", 0),
                    "PASS": s.get("passed", 0),
                    "COMP": s.get("comp", 0),
                    "FAIL": s.get("fail", 0),
                    "PASS%": s.get("pass_percentage", 0.0),
                    "P.I.":  s.get("pi", 0.0),
                    "MAX":   s.get("max_marks", 0),
                    "MIN":   s.get("min_marks", 0),
                    "AVG%":  s.get("avg_marks", 0.0),
                }
                section_rows.append(row)

    # ── Write Subject sheet ───────────────────────────────────────────────
    if subject_rows:
        sub_sheet_name = f"Teacher-Subject{sheet_suffix}"[:31]
        ws_sub = workbook.create_sheet(sub_sheet_name)
        _write_sheet(
            ws_sub,
            f"TEACHER WISE ANALYSIS — SUBJECT DETAILS",
            [("Teacher", 25), ("Designation", 15), ("Subject", 30)],
            subject_rows,
        )

    # ── Write Section sheet ───────────────────────────────────────────────
    if section_rows:
        sec_sheet_name = f"Teacher-Section{sheet_suffix}"[:31]
        ws_sec = workbook.create_sheet(sec_sheet_name)
        sec_stat_hdrs = [
            ("REG", 6), ("ABST", 6), ("APP", 6),
            ("PASS", 6), ("COMP", 6), ("FAIL", 6),
            ("PASS%", 8), ("P.I.", 7),
            ("MAX", 7), ("MIN", 7), ("AVG%", 7),
        ]
        # Build section sheet manually (has MAX/MIN/AVG instead of buckets/grades)
        SEC_HDRS = [("Teacher", 25), ("Designation", 15), ("Section", 10), ("Category", 10)] + sec_stat_hdrs
        total_cols  = len(SEC_HDRS)
        last_col    = get_column_letter(total_cols)

        _write_title_row(ws_sec,  "TEACHER WISE ANALYSIS — SECTION DETAILS", last_col, row=1)
        _write_subtitle_row(ws_sec, class_label, last_col, row=2)
        ws_sec.row_dimensions[3].height = 6

        for col_idx, (hdr, width) in enumerate(SEC_HDRS, start=1):
            cell = ws_sec.cell(row=4, column=col_idx, value=hdr)
            cell.fill      = HEADER_FILL
            cell.font      = HEADER_FONT
            cell.alignment = CENTER
            cell.border    = HEADER_BORDER
            ws_sec.column_dimensions[get_column_letter(col_idx)].width = width

        ws_sec.freeze_panes = "A5"

        row_num = 5
        for rd in section_rows:
            is_total = rd.get("Category") == "Total"
            row_fill = MAIN_ROW_FILL if is_total else NO_FILL
            row_font = DATA_BOLD_FONT if is_total else DATA_FONT

            for col_idx, (hdr, _) in enumerate(SEC_HDRS, start=1):
                val  = rd.get(hdr, "")
                cell = ws_sec.cell(row=row_num, column=col_idx, value=val)
                cell.font      = row_font
                cell.alignment = CENTER if col_idx > 1 else LEFT_ALIGN
                cell.border    = THIN_BORDER
                if row_fill != NO_FILL:
                    cell.fill = row_fill
                if hdr in ("PASS%", "P.I.", "AVG%"):
                    _apply_number_format(cell, val, is_percentage=(hdr in ("PASS%", "AVG%")))
            row_num += 1



def _write_analysis_sheet(workbook, sheet_name, title, data_rows, context_headers, class_label):
    """
    Generic writer for teacher analysis tables.
    data_rows: list of dicts with keys: 
               (context_keys...), Category, App, Pass, Pass %, PI, Grades...
    context_headers: list of (col_name, width)
    class_label: e.g. "Class X"
    """
    # Create valid sheet name (max 31 chars)
    valid_name = sheet_name[:31] 
    
    # Check if sheet exists (rare but possible), if so append
    # But here we are creating fresh
    ws = None
    # Access workbook directly to create
    ws = workbook.create_sheet(valid_name)
    
    # 1. Title
    total_cols = len(context_headers) + 1 + 6 + 6 + 9
    last_col = get_column_letter(total_cols)
    _write_title_row(ws, title, last_col, row=1)
    
    # 2. Subtitle
    _write_subtitle_row(ws, class_label, last_col, row=2, exam_year=exam_year)
    
    # 3. Spacer
    ws.row_dimensions[3].height = 6
    
    # 4. Header Row (shifted to 4)
    row_num = 4
    col_idx = 1
    
    # Context Headers
    for header, width in context_headers:
        cell = ws.cell(row=row_num, column=col_idx)
        cell.value = header
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = HEADER_BORDER
        ws.column_dimensions[get_column_letter(col_idx)].width = width
        col_idx += 1
        
    headers = [
        ("Category", 10), ("App", 6), ("Pass", 6), ("Comp", 6), ("E.R.", 6),
        ("Pass %", 8), ("P.I.", 6)
    ]
    headers += [("90-100", 6), ("75-89", 6), ("60-74", 6), ("45-59", 6), ("33-44", 6), ("< 33", 6)] # Buckets
    
    grade_keys = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]  # Standard for all formats (KVS clarification F.No. 11311/2024-25)
    for g in grade_keys:
        headers.append((g, 4))
    
    for header, width in headers:
        cell = ws.cell(row=row_num, column=col_idx)
        cell.value = header
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = CENTER
        cell.border = HEADER_BORDER
        ws.column_dimensions[get_column_letter(col_idx)].width = width
        col_idx += 1
        
    ws.freeze_panes = "A5"
    
    # 5. Data Rows
    row_num = 5
    for i, row_data in enumerate(data_rows):
        is_total = row_data.get('Category') == 'Total'
        is_alt = (row_num - 4) % 2 == 1
        
        row_fill = MAIN_ROW_FILL if is_total else (ALT_ROW_FILL if is_alt else NO_FILL)
        row_font = DATA_BOLD_FONT if is_total else DATA_FONT
        
        c = 1
        # Write Context
        for header, _ in context_headers:
            val = row_data.get(header, '')
            cell = ws.cell(row=row_num, column=c)
            cell.value = val
            cell.font = row_font
            cell.alignment = LEFT_ALIGN
            cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill
            c += 1
            
        # Write Standard Stats
        std_keys = ['Category', 'App', 'Pass', 'Comp', 'E.R.', 'Pass %', 'P.I.']
        for key in std_keys:
            val = row_data.get(key, '')
            cell = ws.cell(row=row_num, column=c)
            cell.value = val
            
            # Apply formatting if it's Pass % or P.I.
            if key in ['Pass %', 'P.I.']:
                 _apply_number_format(cell, val, is_percentage=(key == 'Pass %'))
                 
            cell.font = row_font
            cell.alignment = CENTER
            cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill
            c += 1
        
        # Buckets
        buckets = row_data.get('buckets', {})
        b_keys = ["90-100", "75-89.9", "60-74.9", "45-59.9", "33-44.9", "< 33"]
        for bk in b_keys:
            cell = ws.cell(row=row_num, column=c)
            cell.value = buckets.get(bk, 0)
            cell.font = row_font
            cell.alignment = CENTER
            cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill
            c += 1
            
        # Grades
        grades = row_data.get('grades', {})
        for g in grade_keys:
            cell = ws.cell(row=row_num, column=c)
            cell.value = grades.get(g, 0)
            cell.font = row_font
            cell.alignment = CENTER
            cell.border = THIN_BORDER
            if row_fill != NO_FILL: cell.fill = row_fill
            c += 1
            
        row_num += 1



# ─── New Export Architecture ─────────────────────────────────────────────

def export_combined_report(output_path, data_x=None, data_xii=None, shift_label=None):
    """
    Exports combined report for Class X and XII.
    data_x, data_xii: Dicts containing 'students', 'kv_summary', etc.
    """

    with pd.ExcelWriter(output_path, engine='openpyxl') as writer:
        workbook = writer.book
        
        # 1. Combined School Summary
        summary_rows = []
        school_name = ""
        exam_year = ""
        format_version = "2025"
        if data_xii: 
            exam_year = data_xii.get('exam_year', "")
            format_version = data_xii.get('format_version', "2025")
        elif data_x: 
            exam_year = data_x.get('exam_year', "")
            format_version = data_x.get('format_version', "2025")
            
        def add_summary_rows(kv_sum, prefix):
            nonlocal school_name
            if not kv_sum: return
            local_summary = kv_sum.get('school_summary', {})
            if not school_name and not kwargs.get('school_name'): pass # Handled cleanly below
            
            breakdown = kv_sum.get('gender_breakdown', {})
            cats = [('Boys', 'M'), ('Girls', 'F'), ('Total', 'Total')]
            for label, key in cats:
                stats = breakdown.get(key, {})
                row_data = stats.copy()
                row_data['label'] = f"{prefix} {label}"
                row_data['fail'] = stats.get('fail', 0) + stats.get('essential_repeat', 0)
                summary_rows.append(row_data)

        if data_x: add_summary_rows(data_x.get('kv_summary'), "Class X")
        if data_xii: add_summary_rows(data_xii.get('kv_summary'), "Class XII")
            
        shift_suffix = f" ({shift_label})" if shift_label and shift_label != "Select" else ""
        title = f"SCHOOL PROFICIENCY REPORT: {school_name or summary_rows[0].get('school_name', '') if summary_rows else ''}{shift_suffix}"
        if exam_year:
            title += f" — {exam_year}"
        
        _create_formatted_summary_sheet(workbook, 'School_Summary', title, summary_rows, "Class X & XII", exam_year=exam_year, format_version=format_version)
        
        # 2. Results
        # For Class X: Subject Sheets have NO suffix (e.g. "041"), Index is "Index_Class_X"
        if data_x:
            _write_class_analysis_results(writer, data_x, "Class X", " (Class X)", "_X", shift_label, 
                                          index_name="Index_Class_X", subject_suffix="", exam_year=exam_year)
        # For Class XII: Subject Sheets have suffix (e.g. "041_XII") to avoid collision if codes overlap, Index is "Index_Class_XII"
        if data_xii:
            _write_class_analysis_results(writer, data_xii, "Class XII", " (Class XII)", "_XII", shift_label,
                                          index_name="Index_Class_XII", subject_suffix="_XII", exam_year=exam_year)




@contextlib.contextmanager
def _workbook_writer(path):
    """Writes the workbook to a file, or, without a path, only builds it in memory to print it as PDF."""
    if path:
        with pd.ExcelWriter(path, engine='openpyxl') as writer:
            yield writer
    else:
        yield pd.ExcelWriter(io.BytesIO(), engine='openpyxl')


def export_to_excel(students, kv_summary, subject_summary, output_path, 
                    main_class=None,
                    stream_data=None, ro_data=None, toppers_data_main5=None, toppers_data_best5=None, sub_toppers_data=None,
                    students_90_main=None, students_90_best5=None, students_a1=None, students_a1_main=None, students_a1_best5=None,
                    category_data=None, failure_analysis_data=None, shift_label=None,
                    teacher_data=None, section_data=None, shift_data=None, subject_shift_agg=None,
                    exam_year="", school_name="", kv_summary_rows=None, format_version="2025", report_settings=None, sheets=None):

    
    # Bundle into data dict
    data = {
        'students': students, 'kv_summary': kv_summary, 'subject_summary': subject_summary,
        'main_class': main_class, 'stream_data': stream_data,
        'toppers_data_main5': toppers_data_main5, 'toppers_data_best5': toppers_data_best5, 'sub_toppers_data': sub_toppers_data,
        'students_90_main': students_90_main, 'students_90_best5': students_90_best5, 'students_a1': students_a1,
        'students_a1_main': students_a1_main, 'students_a1_best5': students_a1_best5,
        'failure_analysis_data': failure_analysis_data, 'teacher_data': teacher_data,
        'section_data': section_data, 'shift_data': shift_data,
        'subject_shift_agg': subject_shift_agg,
        'kv_summary_rows': kv_summary_rows, 'format_version': format_version
    }
    

    
    class_name = main_class or "Class"
    if main_class == "CLASS_X": class_name = "Class X"
    elif main_class == "CLASS_XII": class_name = "Class XII"
    
    shift_suffix = f" ({shift_label})" if shift_label and shift_label != "Select" else ""

    # output_path None: returns the same report as PDF
    with _workbook_writer(output_path) as writer:
        workbook = writer.book
        
        # 1. School Summary (Single Class)
        school_rows = []
        multi_rows = data.get('kv_summary_rows', [])
        if not multi_rows:
            # Fallback
            multi_rows = [{"mode_label": "Main 5 Subjects", "kv_summary": kv_summary}]
        
        sch_name_display = school_name
        sch_code_display = ""
        
        for m_row in multi_rows:
            m_label = m_row.get("mode_label", "Summary")
            kv_sum = m_row.get('kv_summary', {})
            if not kv_sum: continue
            
            summary_data = kv_sum.get('school_summary', {})
            if not sch_name_display:
                sch_name_display = summary_data.get('school_name', '')
            if not sch_code_display and summary_data.get('school_code'):
                sch_code_display = f" [{summary_data.get('school_code')}]"
                
            breakdown = kv_sum.get('gender_breakdown', {})
            cats = [('Boys', 'M'), ('Girls', 'F'), ('Total', 'Total')]
            for label, key in cats:
                stats = breakdown.get(key, {})
                row_data = stats.copy()
                row_data['label'] = f"[{m_label}] {label}"
                row_data['fail'] = stats.get('fail', 0) + stats.get('essential_repeat', 0)
                school_rows.append(row_data)
                
            school_rows.append({"label": ""})
            
        title = f"SCHOOL PROFICIENCY REPORT: {sch_name_display}{sch_code_display} - {class_name}{shift_suffix}"

        if exam_year:
            title += f" — {exam_year}"
        _create_formatted_summary_sheet(workbook, 'School_Summary', title, school_rows, class_name, exam_year=exam_year, format_version=format_version)
        
        # 2. Detailed Sheets (No suffix for single export)
        _write_class_analysis_results(writer, data, class_name, "", "", shift_label, exam_year=exam_year)
        keep_sheets(workbook, sheets)
        if not output_path:
            return pdf_bytes(workbook, sch_name_display, exam_year, report_settings, f"Result analysis {class_name}")
        finish_workbook(workbook, sch_name_display, exam_year, report_settings)
    



def _write_section_subject_sheet(workbook, subject_shift_agg, class_display_label,
                                  sheet_suffix="", format_version="2025", exam_year=""):
    """
    Writes a 'SecSubject_Analysis' sheet with the structure:
        Shift N  (divider row)
          Subject name [code]  (sub-header row)
            Section A | App | Pass | Fail | Pass% | Avg % | Max | Min | buckets | grades
            Section B | ...
          Subject name [code]
            ...
        Shift N+1
          ...
    Subject-level Total stats only (no Boys/Girls breakdown).
    """
    sheet_name = f"SecSubject_Analysis{sheet_suffix}"[:31]
    ws = workbook.create_sheet(title=sheet_name)

    grade_keys = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]  # Standard for all formats (KVS clarification F.No. 11311/2024-25)

    # ── Style constants specific to this sheet ──────────────────────────
    SHIFT_FILL   = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    SHIFT_FONT   = Font(size=11, bold=True, color="FFFFFF", name="Calibri")
    SUBJ_FILL    = PatternFill(start_color="2E75B6", end_color="2E75B6", fill_type="solid")
    SUBJ_FONT    = Font(size=10, bold=True, color="FFFFFF", name="Calibri")
    SEC_FONT     = Font(size=9, color="000000", name="Calibri")
    SEC_BOLD     = Font(size=9, bold=True, color="000000", name="Calibri")
    _CENTER      = Alignment(horizontal="center", vertical="center")
    _LEFT        = Alignment(horizontal="left", vertical="center")
    _THIN_BORDER = Border(
        left=Side(style="thin"), right=Side(style="thin"),
        top=Side(style="thin"), bottom=Side(style="thin")
    )

    # ── Build column headers ─────────────────────────────────────────────
    data_headers = [
        ("Section",  10),
        ("App",       6),  ("Pass",  6),  ("Fail",  6),
        ("Pass%",     8),  ("Avg %", 9),
        ("Max",       6),  ("Min",   6),
        ("90-100",    7),  ("75-89", 7),  ("60-74", 7),
        ("45-59",     7),  ("33-44", 7),  ("<33",   6),
    ]
    for g in grade_keys:
        data_headers.append((g, 5))
    total_cols = len(data_headers)

    # ── Title rows ───────────────────────────────────────────────────────
    title_text = f"SECTION-WISE SUBJECT ANALYSIS — {class_display_label}"
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=total_cols)
    tc = ws.cell(row=1, column=1, value=title_text)
    tc.font   = Font(size=13, bold=True, color="FFFFFF", name="Calibri")
    tc.fill   = PatternFill(start_color="1F3864", end_color="1F3864", fill_type="solid")
    tc.alignment = _CENTER

    subtitle = class_display_label + (f" | Year {exam_year}" if exam_year else "")
    ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=total_cols)
    sc = ws.cell(row=2, column=1, value=subtitle)
    sc.font      = Font(size=10, bold=True, color="1F3864", name="Calibri")
    sc.alignment = _CENTER

    ws.row_dimensions[3].height = 5  # spacer

    current_row = 4

    # ── Gather and sort shifts ───────────────────────────────────────────
    all_shifts = set()
    for sub_data in subject_shift_agg.values():
        all_shifts.update(sub_data.get('shifts', {}).keys())

    for shift_num in sorted(all_shifts):
        # ── Shift divider row ────────────────────────────────────────────
        ws.merge_cells(
            start_row=current_row, start_column=1,
            end_row=current_row, end_column=total_cols
        )
        shift_cell = ws.cell(row=current_row, column=1, value=f"  Shift {shift_num}")
        shift_cell.font      = SHIFT_FONT
        shift_cell.fill      = SHIFT_FILL
        shift_cell.alignment = _LEFT
        ws.row_dimensions[current_row].height = 18
        current_row += 1

        # ── Sort subjects by name ─────────────────────────────────────────
        sorted_subs = sorted(
            subject_shift_agg.items(),
            key=lambda kv: kv[1].get('subject_name', kv[0])
        )

        for code, sub_data in sorted_subs:
            shifts_map = sub_data.get('shifts', {})
            if shift_num not in shifts_map:
                continue
            sec_map = shifts_map[shift_num]
            if not sec_map:
                continue

            sub_name = sub_data.get('subject_name', f'Subject {code}')

            # ── Subject sub-header ────────────────────────────────────────
            ws.merge_cells(
                start_row=current_row, start_column=1,
                end_row=current_row, end_column=total_cols
            )
            subj_cell = ws.cell(
                row=current_row, column=1,
                value=f"  {sub_name}  [{code}]"
            )
            subj_cell.font      = SUBJ_FONT
            subj_cell.fill      = SUBJ_FILL
            subj_cell.alignment = _LEFT
            ws.row_dimensions[current_row].height = 16
            current_row += 1

            # ── Column header row ─────────────────────────────────────────
            for col_idx, (h_label, col_width) in enumerate(data_headers, start=1):
                hc = ws.cell(row=current_row, column=col_idx, value=h_label)
                hc.font      = Font(size=9, bold=True, color="FFFFFF", name="Calibri")
                hc.fill      = PatternFill(start_color="5B9BD5", end_color="5B9BD5", fill_type="solid")
                hc.alignment = _CENTER
                hc.border    = _THIN_BORDER
                ws.column_dimensions[get_column_letter(col_idx)].width = col_width
            current_row += 1

            # ── Section data rows (sorted alphabetically) ──────────────────
            is_alt = False
            for sec_name in sorted(sec_map.keys()):
                s = sec_map[sec_name]
                row_fill = (
                    PatternFill(start_color="EDF2F9", end_color="EDF2F9", fill_type="solid")
                    if is_alt else PatternFill(fill_type=None)
                )

                row_vals = [
                    sec_name,
                    s.get('appeared', 0),
                    s.get('passed', 0),
                    s.get('fail', 0),
                    s.get('pass_percentage', 0.0),
                    s.get('avg_marks', 0.0),
                    s.get('max_marks', 0),
                    s.get('min_marks', 0),
                    s['buckets'].get('90-100', 0),
                    s['buckets'].get('75-89.9', 0),
                    s['buckets'].get('60-74.9', 0),
                    s['buckets'].get('45-59.9', 0),
                    s['buckets'].get('33-44.9', 0),
                    s['buckets'].get('< 33', 0),
                ]
                for g in grade_keys:
                    row_vals.append(s['grades'].get(g, 0))

                for col_idx, val in enumerate(row_vals, start=1):
                    dc = ws.cell(row=current_row, column=col_idx, value=val)
                    dc.font      = SEC_FONT
                    dc.border    = _THIN_BORDER
                    dc.alignment = _CENTER if col_idx > 1 else _LEFT
                    if row_fill.fill_type:
                        dc.fill = row_fill
                    # Format percentage columns
                    if col_idx == 5 and isinstance(val, (int, float)):
                        dc.number_format = '0.00'

                current_row += 1
                is_alt = not is_alt

            # Small spacer between subjects
            current_row += 1

        # Spacer between shifts
        current_row += 1

    ws.freeze_panes = "A4"


def _write_class_analysis_results(writer, data, class_display_label, title_suffix, sheet_suffix, shift_label, index_name=None, subject_suffix=None, exam_year="", school_name=""):

    """
    Writes Index and detailed sheets for a specific class.
    sheet_suffix: Appended to generic sheet names (e.g. "_X")
    index_name: Override for Index sheet name.
    subject_suffix: Override suffix for subject sheets. If None, uses sheet_suffix.
    """
    workbook = writer.book
    shift_label_str = f" ({shift_label})" if shift_label and shift_label != "Select" else ""
    full_shift_suffix = f"{title_suffix}{shift_label_str}" 
    
    # Resolve optional naming args
    final_index_name = index_name if index_name else f"Index{sheet_suffix}"
    final_subject_suffix = subject_suffix if subject_suffix is not None else sheet_suffix

    # Unpack
    students = data.get('students')
    subject_summary = data.get('subject_summary')
    main_class = data.get('main_class')
    stream_data = data.get('stream_data')
    toppers_data_main5 = data.get('toppers_data_main5')
    toppers_data_best5 = data.get('toppers_data_best5')
    sub_toppers_data = data.get('sub_toppers_data')
    students_90_main = data.get('students_90_main')
    students_90_best5 = data.get('students_90_best5')
    students_a1 = data.get('students_a1')
    students_a1_main = data.get('students_a1_main')
    students_a1_best5 = data.get('students_a1_best5')
    failure_analysis_data = data.get('failure_analysis_data')
    teacher_data = data.get('teacher_data')
    format_version = data.get('format_version', '2025')
    
    # FALLBACK teacher data
    if not teacher_data and students:
         try:
            from core.teacher_aggregation import aggregate_teacher_data
            teacher_data = aggregate_teacher_data(students, main_class)
         except: pass

    # 1. Index Sheet
    sub_data = {}
    if main_class and main_class in subject_summary:
        sub_data = subject_summary[main_class]
    else:
        # Fallback to first key
        for cls, d in subject_summary.items():
            if d: sub_data = d; break
    
    # Use valid sheet name for Index
    final_index_name = final_index_name[:31]
    
    index_rows = []
    for code in sorted(sub_data.keys()):
        sheet_target = f"{code}{final_subject_suffix}"
        # Ensure sheet name valid (31 chars)
        sheet_target = sheet_target[:31]
        
        index_rows.append({
            "Sl. No.": len(index_rows) + 1,
            "Subject Name": sub_data[code]['subject_name'],
            "Subject Code": code,
            "Link": "Go to Analysis"
        })
        
    df_index = pd.DataFrame(index_rows)
    
    if not df_index.empty:
        df_index.to_excel(writer, sheet_name=final_index_name, startrow=2, index=False)
        
        ws_idx = writer.sheets[final_index_name]
        _write_title_row(ws_idx, f"SUBJECT INDEX - {class_display_label}{full_shift_suffix}", 'D', row=1)
        
        _write_subtitle_row(ws_idx, class_display_label, 'D', row=2, exam_year=exam_year)
        
        for col_idx in range(1, 5):
            cell = ws_idx.cell(row=3, column=col_idx)
            cell.fill = HEADER_FILL
            cell.font = HEADER_FONT
            cell.alignment = CENTER
            cell.border = HEADER_BORDER
        
        max_row = ws_idx.max_row
        if max_row > 3:
            _style_data_rows(ws_idx, 4, max_row, 1, 4, bold_first_col=False)
            
            sorted_codes = sorted(sub_data.keys())
            for i, code in enumerate(sorted_codes):
                r = i + 4
                if r <= max_row:
                    cell = ws_idx.cell(row=r, column=4)
                    sheet_tgt = f"{code}{final_subject_suffix}"[:31]
                    cell.hyperlink = f"#'{sheet_tgt}'!A1"
                    cell.font = LINK_FONT
            
        ws_idx.column_dimensions['A'].width = 10
        ws_idx.column_dimensions['B'].width = 40
        ws_idx.column_dimensions['C'].width = 15
        ws_idx.column_dimensions['D'].width = 18
        ws_idx.freeze_panes = "A4"

    # 2. Subject Sheets
    for code in sorted(sub_data.keys()):
        sub_info = sub_data[code]
        s_name = sub_info['subject_name']
        s_breakdown = sub_info.get('gender_breakdown', {})
        
        sheet_rows = []
        cats = [('Boys', 'M'), ('Girls', 'F'), ('Total', 'Total')]
        for label, key in cats:
            stats = s_breakdown.get(key, {})
            s_grades = stats.get('grades', {})
            s_buckets = stats.get('buckets', {})
            row = {
                    "Category": label,
                    "Reg": stats.get('registered', stats.get('appeared', 0)),
                    "Abst": stats.get('absent', 0),
                    "App": stats.get('appeared', 0),
                    "Pass": stats.get('passed', 0),
                    "Fail": stats.get('fail', 0),
                    "Pass%": stats.get('pass_percentage', 0),
                    "P.I.": stats.get('average_pi', 0),
                    "Max Mrk": stats.get('max_marks', 0),
                    "Min Mrk": stats.get('min_marks', 0),
                    "Avg%": stats.get('avg_marks', 0),
                    "90-100": s_buckets.get('90-100', 0),
                    "75-89.9": s_buckets.get('75-89.9', 0),
                    "60-74.9": s_buckets.get('60-74.9', 0),
                    "45-59.9": s_buckets.get('45-59.9', 0),
                    "33-44.9": s_buckets.get('33-44.9', 0),
                    "< 33": s_buckets.get('< 33', 0),
                    "A1": s_grades.get('A1', 0), "A2": s_grades.get('A2', 0),
                    "B1": s_grades.get('B1', 0), "B2": s_grades.get('B2', 0),
                    "C1": s_grades.get('C1', 0), "C2": s_grades.get('C2', 0),
                    "E": s_grades.get('E', 0),
            }
            # D1/D2 standard for all formats (KVS clarification F.No. 11311/2024-25)
            row.update({"D1": s_grades.get('D1', 0), "D2": s_grades.get('D2', 0)})
            row["NxW"] = stats.get('nxw', 0)
            sheet_rows.append(row)
            
        df_sub = pd.DataFrame(sheet_rows)
        grade_cols = ["A1", "A2", "B1", "B2", "C1", "C2", "D1", "D2", "E"]  # Standard for all formats (KVS clarification F.No. 11311/2024-25)
        cols = ["Category", "Reg", "Abst", "App", "Pass", "Fail", "Pass%",
                "P.I.", "Max Mrk", "Min Mrk", "Avg%",
                "90-100", "75-89.9", "60-74.9", "45-59.9", "33-44.9", "< 33"] + grade_cols + ["NxW"]
        df_sub = df_sub.reindex(columns=cols)
        
        sheet_name = f"{code}{final_subject_suffix}"
        df_sub.to_excel(writer, sheet_name=sheet_name, startrow=3, index=False)
        
        ws = writer.sheets[sheet_name]
        num_cols = len(cols)
        last_col = get_column_letter(num_cols)
        
        _write_title_row(ws, f"SUBJECT WISE ANALYSIS: {s_name} [{code}]{full_shift_suffix}", last_col, row=1)
        
        _write_subtitle_row(ws, class_display_label, last_col, row=2)
        
        # Spacer Row
        ws.row_dimensions[3].height = 6
        
        for col_idx in range(1, num_cols + 1):
             cell = ws.cell(row=4, column=col_idx)
             cell.fill = HEADER_FILL
             cell.font = HEADER_FONT
             cell.alignment = CENTER
             cell.border = HEADER_BORDER
             
        max_row = ws.max_row
        if max_row > 4:
            for row_idx in range(5, max_row + 1):
                is_total = str(ws.cell(row=row_idx, column=1).value).lower() == 'total'
                is_alt = (row_idx - 5) % 2 == 1
                for col_idx in range(1, num_cols + 1):
                    cell = ws.cell(row=row_idx, column=col_idx)
                    cell.border = THIN_BORDER
                    cell.alignment = CENTER if col_idx > 1 else LEFT_ALIGN
                    
                    # Apply Number Format to Pass% (col 7), P.I. (col 8), Avg% (col 11)
                    if col_idx in (7, 8, 11):
                        _apply_number_format(cell, cell.value, is_percentage=(col_idx in (7, 11)))
                        
                    if is_total:
                        cell.font = DATA_BOLD_FONT
                        cell.fill = MAIN_ROW_FILL
                    else:
                        cell.font = DATA_FONT
                        if is_alt: cell.fill = ALT_ROW_FILL
                        
        ws.column_dimensions['A'].width = 12
        for x in range(2, 9): ws.column_dimensions[get_column_letter(x)].width = 10  # Reg-PI
        for x in range(9, 12): ws.column_dimensions[get_column_letter(x)].width = 10  # Max/Min/Avg%
        for x in range(12, 18): ws.column_dimensions[get_column_letter(x)].width = 8  # Buckets
        for x in range(18, 18 + len(grade_cols)): ws.column_dimensions[get_column_letter(x)].width = 6  # Grades
        ws.column_dimensions[get_column_letter(18 + len(grade_cols))].width = 7   # NxW
        
        ws.freeze_panes = "A5"
        
        # Append Detailed Student Data Section for this Subject
        current_max_row = ws.max_row
        dt_start_row = current_max_row + 2
        
        # Calculate Total Students and sort by marks descending (toppers first)
        subj_students = [s for s in (students or []) if any(str(sub.get('subject_code')) == code for sub in s.get('subjects', []))]

        def _subject_marks_key(student):
            sub_info = next((sub for sub in student.get('subjects', []) if str(sub.get('subject_code')) == code), {})
            try:
                return -int(str(sub_info.get('marks', 0)).strip())  # negate for descending sort
            except (ValueError, TypeError):
                return 1  # absent / non-numeric → pushed to bottom

        subj_students.sort(key=_subject_marks_key)
        student_count = len(subj_students)

        
        ws.merge_cells(start_row=dt_start_row, start_column=1, end_row=dt_start_row, end_column=9)
        cell = ws.cell(row=dt_start_row, column=1, value=f"STUDENT DETAILS: {s_name} [{code}] — Total Students: {student_count}")
        cell.font = SUB_TITLE_FONT
        
        dt_start_row += 1
        
        # Write Headers with merged Name column (columns 3, 4, 5)
        ws.cell(row=dt_start_row, column=1, value="S.No").font = HEADER_FONT
        ws.cell(row=dt_start_row, column=1).fill = HEADER_FILL
        ws.cell(row=dt_start_row, column=1).alignment = CENTER
        ws.cell(row=dt_start_row, column=1).border = THIN_BORDER
        
        ws.cell(row=dt_start_row, column=2, value="Roll No").font = HEADER_FONT
        ws.cell(row=dt_start_row, column=2).fill = HEADER_FILL
        ws.cell(row=dt_start_row, column=2).alignment = CENTER
        ws.cell(row=dt_start_row, column=2).border = THIN_BORDER
        
        ws.merge_cells(start_row=dt_start_row, start_column=3, end_row=dt_start_row, end_column=5)
        name_cell = ws.cell(row=dt_start_row, column=3, value="Student Name")
        name_cell.font = HEADER_FONT
        name_cell.fill = HEADER_FILL
        name_cell.alignment = CENTER
        for cx in range(3, 6): ws.cell(row=dt_start_row, column=cx).border = THIN_BORDER
        
        remaining_headers = ["Category", "Marks", "Grade", "Status"]
        for i, h in enumerate(remaining_headers):
            c = 6 + i
            hc = ws.cell(row=dt_start_row, column=c, value=h)
            hc.font = HEADER_FONT
            hc.fill = HEADER_FILL
            hc.alignment = CENTER
            hc.border = THIN_BORDER
        
        dt_start_row += 1
        is_alt = False
        
        for s_no, student in enumerate(subj_students, 1):
            sub_info = next((sub for sub in student.get('subjects', []) if str(sub.get('subject_code')) == code), {})
            cat = "Boys" if str(student.get("gender", "")).upper() in ("M", "BOY", "MALE") else "Girls"
            
            # Derive subject-specific status from grade/marks
            sub_grade = str(sub_info.get("grade", "")).strip().upper()
            sub_marks_str = str(sub_info.get("marks", "")).strip().upper()
            
            is_absent = sub_grade in ('AB', 'ABSENT', 'ABST') or sub_marks_str in ('AB', 'ABSENT', 'ABST')
            is_fail = sub_grade in ('E', 'F', 'FAIL')
            
            if not is_absent and not is_fail:
                if sub_marks_str.isdigit():
                    if int(sub_marks_str) < 33:
                        is_fail = True
                elif not sub_marks_str and not sub_grade:
                    # Both marks and grade are empty -> Absent
                    is_absent = True
            
            if is_absent:
                sub_status = "ABSENT"
            elif is_fail:
                sub_status = "FAIL"
            else:
                sub_status = "PASS"
            
            ws.cell(row=dt_start_row, column=1, value=s_no).alignment = CENTER
            ws.cell(row=dt_start_row, column=2, value=student.get("roll_no")).alignment = CENTER
            
            ws.merge_cells(start_row=dt_start_row, start_column=3, end_row=dt_start_row, end_column=5)
            ws.cell(row=dt_start_row, column=3, value=student.get("name")).alignment = LEFT_ALIGN
            
            ws.cell(row=dt_start_row, column=6, value=cat).alignment = CENTER
            ws.cell(row=dt_start_row, column=7, value=sub_info.get("marks", "")).alignment = CENTER
            ws.cell(row=dt_start_row, column=8, value=sub_info.get("grade", "")).alignment = CENTER
            ws.cell(row=dt_start_row, column=9, value=sub_status).alignment = CENTER
            
            # Red fill for FAIL and ABSENT rows
            fail_fill = PatternFill(start_color="FFCCCC", end_color="FFCCCC", fill_type="solid")
            absent_fill = PatternFill(start_color="FFE0CC", end_color="FFE0CC", fill_type="solid")
            fail_font = Font(name='Calibri', size=10, bold=True, color="CC0000")
            
            for cx in range(1, 10):
                cell_format = ws.cell(row=dt_start_row, column=cx)
                cell_format.border = THIN_BORDER
                if is_fail:
                    cell_format.fill = fail_fill
                    cell_format.font = fail_font
                elif is_absent:
                    cell_format.fill = absent_fill
                    cell_format.font = DATA_FONT
                else:
                    cell_format.font = DATA_FONT
                    if is_alt: cell_format.fill = ALT_ROW_FILL
                
            is_alt = not is_alt
            dt_start_row += 1

        
    # 3. Student Details
    df_stud = _create_formatted_student_df(students, main_class)
    if not df_stud.empty:
        sheet_name = f"Student_Details{sheet_suffix}"
        df_stud.to_excel(writer, sheet_name=sheet_name, index=False)
        ws_stud = writer.sheets[sheet_name]
        _style_detail_sheet(ws_stud, f"STUDENT DETAILS - {class_display_label}{full_shift_suffix}", len(df_stud.columns), class_display_label, exam_year=exam_year)
        
    # ─── New Export Architecture ─────────────────────────────────────────────

    # 4. Streams
    if stream_data:
        stream_rows = []
        for stream, categories in stream_data.items():
            total_stats = categories.get('Total', {})
            row_data = total_stats.copy()
            row_data['label'] = stream
            stream_rows.append(row_data)
        
        sheet_name = f"Stream_Analysis{sheet_suffix}"
        _create_formatted_summary_sheet(workbook, sheet_name, f"STREAM WISE ANALYSIS: {full_shift_suffix}", stream_rows, "Class XII", exam_year=exam_year, format_version=format_version)

    # 4b. Section-wise Analysis (Summary)
    section_data = data.get('section_data')
    if section_data:
        section_rows = []
        for sec_name in sorted(section_data.keys()):
            categories = section_data[sec_name]
            cats = [('Boys', 'Boys'), ('Girls', 'Girls'), ('Total', 'Total')]
            for label, key in cats:
                stats = categories.get(key, {})
                row_data = stats.copy()
                row_data['label'] = f"Section {sec_name} - {label}"
                section_rows.append(row_data)
            # Spacer row between sections
            section_rows.append({"label": ""})

        sheet_name = f"Section_Analysis{sheet_suffix}"
        _create_formatted_summary_sheet(
            workbook, sheet_name,
            f"SECTION WISE ANALYSIS{full_shift_suffix}",
            section_rows, class_display_label, exam_year=exam_year, format_version=format_version
        )

    # 4c. Section-wise Subject Analysis (new sheet)
    subject_shift_agg = data.get('subject_shift_agg')
    if subject_shift_agg:
        _write_section_subject_sheet(
            workbook,
            subject_shift_agg,
            class_display_label,
            sheet_suffix=sheet_suffix,
            format_version=format_version,
            exam_year=exam_year,
        )

    # 4c. Shift-wise Analysis
    shift_data = data.get('shift_data')
    if shift_data and len(shift_data) > 1:
        shift_rows = []
        for shift_num in sorted(shift_data.keys()):
            categories = shift_data[shift_num]
            shift_label_str = f"Shift {shift_num}"
            cats = [('Boys', 'Boys'), ('Girls', 'Girls'), ('Total', 'Total')]
            for label, key in cats:
                stats = categories.get(key, {})
                row_data = stats.copy()
                row_data['label'] = f"{shift_label_str} - {label}"
                shift_rows.append(row_data)
            # Spacer row between shifts
            shift_rows.append({"label": ""})
        
        sheet_name = f"Shift_Analysis{sheet_suffix}"
        _create_formatted_summary_sheet(
            workbook, sheet_name,
            f"SHIFT WISE ANALYSIS{full_shift_suffix}",
            shift_rows, class_display_label, exam_year=exam_year, format_version=format_version
        )

    # 5. Teacher Analysis
    if teacher_data:
        _write_teacher_detailed_sheet(workbook, teacher_data, class_display_label, sheet_suffix=sheet_suffix, format_version=format_version)

    # 6. Overall Toppers (Main 5 & Best 5) — two tables on one sheet
    has_main5 = toppers_data_main5 and len(toppers_data_main5) > 0
    has_best5 = toppers_data_best5 and len(toppers_data_best5) > 0

    if has_main5 or has_best5:
        sheet_name = f"Overall_Toppers{sheet_suffix}"

        # ── Helper: determine column layout (shared by both tables) ──
        is_xii = "XII" in str(main_class)
        all_toppers = (toppers_data_main5 or []) + (toppers_data_best5 or [])
        max_subs = max((len(t.get('subjects', [])) for t in all_toppers), default=5)
        if max_subs < 5:
            max_subs = 5

        # Column definition: Rank, Roll No, Name, [Stream], Gender, Sub1, Mrk1, Grd1, ..., Total Marks, Percentage
        base_headers = ["Rank", "Roll No", "Name"]
        if is_xii:
            base_headers.append("Stream")
        base_headers.append("Gender")

        sub_headers = []
        for i in range(1, max_subs + 1):
            sub_headers.extend([f"Subject {i}", f"Marks_{i}", f"Grade_{i}"])

        end_headers = ["Total Marks", "Percentage"]
        all_headers = base_headers + sub_headers + end_headers
        num_cols = len(all_headers)
        last_col_letter = get_column_letter(num_cols)

        # Find the percentage column index (1-based)
        pct_col_idx = all_headers.index("Percentage") + 1

        # ── Helper: build row data list from a topper entry ──
        def _topper_row_values(t):
            vals = [t.get('rank', ''), t.get('roll_no', ''), t.get('name', '')]
            if is_xii:
                vals.append(t.get('stream', ''))
            vals.append(t.get('gender', ''))

            subjects = t.get('subjects', [])
            subjects_sorted = sorted(subjects, key=lambda x: str(x.get('subject_code', '999')))
            for i in range(max_subs):
                if i < len(subjects_sorted):
                    sub = subjects_sorted[i]
                    code = sub.get('subject_code')
                    name = get_subject_name(main_class, code)
                    vals.append(f"{name} ({code})" if name else str(code))
                    vals.append(sub.get('marks', ''))
                    vals.append(sub.get('grade', ''))
                else:
                    vals.extend(['', '', ''])

            vals.append(t.get('total_marks', 0))
            pct = t.get('percentage', 0)
            vals.append(pct / 100.0 if pct > 1.0 else pct)
            return vals

        # ── Helper: write one complete table block starting at `start_row` ──
        # Returns the row number AFTER the last data row (next available row)
        def _write_toppers_table(ws, start_row, title_text, topper_list):
            r = start_row

            # Row 1: Title
            ws.merge_cells(f'A{r}:{last_col_letter}{r}')
            tc = ws.cell(row=r, column=1, value=title_text)
            tc.font = TITLE_FONT
            tc.fill = TITLE_FILL
            tc.alignment = CENTER
            style_range_border(ws, r, 'A', r, last_col_letter, THIN_BORDER)
            ws.row_dimensions[r].height = 30
            r += 1

            # Row 2: Subtitle
            ws.merge_cells(f'A{r}:{last_col_letter}{r}')
            sc = ws.cell(row=r, column=1, value=f"{class_display_label} | Year {exam_year}" if exam_year else class_display_label)
            sc.font = SUB_TITLE_FONT
            sc.alignment = CENTER
            sc.fill = PatternFill(start_color="F2F2F2", end_color="F2F2F2", fill_type="solid")
            style_range_border(ws, r, 'A', r, last_col_letter, THIN_BORDER)
            ws.row_dimensions[r].height = 22
            r += 1

            # Row 3: Spacer
            ws.row_dimensions[r].height = 6
            r += 1

            # Row 4 (super-header) & Row 5 (sub-header)
            super_row = r
            sub_row = r + 1
            col = 1

            for hi, h in enumerate(all_headers):
                # Detect Subject groups (Subject N + Marks_N + Grade_N)
                if h.startswith("Subject ") and h.split(" ")[-1].isdigit():
                    # This is a subject group — merge 3 cols in super-header
                    ws.merge_cells(start_row=super_row, start_column=col, end_row=super_row, end_column=col + 2)
                    sup = ws.cell(row=super_row, column=col, value=h)
                    sup.fill = HEADER_FILL
                    sup.font = HEADER_FONT
                    sup.alignment = CENTER
                    style_range_border(ws, super_row, col, super_row, col + 2, HEADER_BORDER)

                    for si, sub_label in enumerate(["Subject", "Marks", "Grade"]):
                        sc = ws.cell(row=sub_row, column=col + si, value=sub_label)
                        sc.fill = SUB_HEADER_FILL
                        sc.font = SUB_HEADER_FONT
                        sc.alignment = CENTER
                        sc.border = HEADER_BORDER
                    # Skip Marks_N and Grade_N in outer loop — they are handled above
                    col += 3

                elif h.startswith("Marks_") or h.startswith("Grade_"):
                    # Already handled as part of the Subject group; skip
                    continue

                else:
                    # Single column — merge super and sub rows vertically
                    ws.merge_cells(start_row=super_row, start_column=col, end_row=sub_row, end_column=col)
                    hc = ws.cell(row=super_row, column=col, value=h)
                    hc.fill = HEADER_FILL
                    hc.font = HEADER_FONT
                    hc.alignment = CENTER
                    style_range_border(ws, super_row, col, sub_row, col, HEADER_BORDER)
                    # Style sub-row cell too (it's merged but needs fill)
                    ws.cell(row=sub_row, column=col).fill = HEADER_FILL
                    col += 1

            r = sub_row + 1  # Data starts here

            # Data rows
            data_start = r
            for t in topper_list:
                vals = _topper_row_values(t)
                for ci, val in enumerate(vals, 1):
                    ws.cell(row=r, column=ci, value=val)
                r += 1
            data_end = r - 1

            # Style data rows
            if data_end >= data_start:
                _style_data_rows(ws, data_start, data_end, 1, num_cols, bold_first_col=True)

                # Format Percentage column
                for dr in range(data_start, data_end + 1):
                    cell = ws.cell(row=dr, column=pct_col_idx)
                    try:
                        v100 = float(cell.value or 0) * 100
                        if abs(v100 - round(v100)) < 1e-9:
                            cell.number_format = '0%'
                        else:
                            cell.number_format = '0.00%'
                    except (TypeError, ValueError):
                        cell.number_format = '0.00%'

            return r  # Next available row

        # ── Create the worksheet and write both tables ──
        # Create an empty sheet first via a dummy write
        pd.DataFrame().to_excel(writer, sheet_name=sheet_name, index=False)
        ws_top = writer.sheets[sheet_name]

        current_row = 1

        # Table 1: Main 5 Subjects
        if has_main5:
            current_row = _write_toppers_table(
                ws_top, current_row,
                f"TOP 10 STUDENTS (MAIN 5 SUBJECTS) - {class_display_label}{full_shift_suffix}",
                toppers_data_main5
            )
            current_row += 1  # Blank row gap between tables

        # Table 2: Best 5 Subjects
        if has_best5:
            current_row = _write_toppers_table(
                ws_top, current_row,
                f"TOP 10 STUDENTS (BEST 5 SUBJECTS) - {class_display_label}{full_shift_suffix}",
                toppers_data_best5
            )

        # Set Rank column width to a reasonable size
        ws_top.column_dimensions['A'].width = 6

        ws_top.freeze_panes = "A6"
        _auto_fit_columns(ws_top)
        # Override Rank column width after auto-fit (it's just a number 1-10)
        ws_top.column_dimensions['A'].width = 6

    if sub_toppers_data:
        df_sub_top = pd.DataFrame(sub_toppers_data)
        disp_cols = {'subject_name': 'Subject', 'marks': 'Marks', 'roll_no': 'Roll No', 'student_name': 'Student Name', 'teacher_name': 'Teacher Name', 'section': 'Section'}
        avail_cols = [c for c in disp_cols.keys() if c in df_sub_top.columns]
        df_sub_top = df_sub_top[avail_cols].rename(columns=disp_cols)
        
        if not df_sub_top.empty:
            sheet_name = f"Subject_Toppers{sheet_suffix}"
            df_sub_top.to_excel(writer, sheet_name=sheet_name, index=False)
            _style_detail_sheet(writer.sheets[sheet_name], f"SUBJECT TOPPERS - {class_display_label}{full_shift_suffix}", len(df_sub_top.columns), class_display_label, exam_year=exam_year)

    ninty_sheets = [
        ("90Plus_Main_Subjects", students_90_main, "STUDENTS WITH >= 90% MARKS IN MAIN SUBJECTS", 5),
        ("90Plus_Best_5_Subjects", students_90_best5, "STUDENTS WITH >= 90% MARKS IN BEST 5 SUBJECTS", 5)
    ]
    
    for s_name, s_data, s_title, n_slots in ninty_sheets:
        if s_data:
            df_90 = _create_topper_df(s_data, main_class=main_class, num_slots=n_slots, criteria='90')
            if not df_90.empty:
                full_s_name = f"{s_name}{sheet_suffix}"[:31]
                df_90.to_excel(writer, sheet_name=full_s_name, index=False)
                ws = writer.sheets[full_s_name]
                _style_detail_sheet(ws, f"{s_title} - {class_display_label}{full_shift_suffix}", len(df_90.columns), class_display_label, exam_year=exam_year)
                ws.column_dimensions['B'].width = 25
                ws.column_dimensions['A'].width = 8
                for i in range(n_slots):
                    base = 6 + (i*3)
                    if "Stream" not in df_90.columns: base -= 1 
                    col_let = get_column_letter(base)
                    ws.column_dimensions[col_let].width = 20
                    ws.column_dimensions[get_column_letter(base+1)].width = 5
                    ws.column_dimensions[get_column_letter(base+2)].width = 5

    a1_sheets = [
        ("A1_All_Subjects", students_a1, "STUDENTS WITH A1 IN ALL SUBJECTS", 6),
        ("A1_Main_Subjects", students_a1_main, "STUDENTS WITH A1 IN MAIN SUBJECTS", 5),
        ("A1_Best_5_Subjects", students_a1_best5, "STUDENTS WITH A1 IN BEST 5 SUBJECTS", 5)
    ]
    
    for s_name, s_data, s_title, n_slots in a1_sheets:
        if s_data:
            df_a1 = _create_topper_df(s_data, main_class=main_class, num_slots=n_slots, criteria='A1')
            if not df_a1.empty:
                full_s_name = f"{s_name}{sheet_suffix}"[:31]
                df_a1.to_excel(writer, sheet_name=full_s_name, index=False)
                ws = writer.sheets[full_s_name]
                _style_detail_sheet(ws, f"{s_title} - {class_display_label}{full_shift_suffix}", len(df_a1.columns), class_display_label, exam_year=exam_year)
                ws.column_dimensions['B'].width = 25
                ws.column_dimensions['A'].width = 8
                for i in range(n_slots):
                    base = 6 + (i*3)
                    if "Stream" not in df_a1.columns: base -= 1 
                    col_let = get_column_letter(base)
                    ws.column_dimensions[col_let].width = 20
                    ws.column_dimensions[get_column_letter(base+1)].width = 5
                    ws.column_dimensions[get_column_letter(base+2)].width = 5

    if failure_analysis_data:
        df_diag = pd.DataFrame(failure_analysis_data)
        # Drop web-UI-only columns that are not needed in Excel export
        for drop_col in ['status_category', 'failed_subject_list']:
            if drop_col in df_diag.columns:
                df_diag = df_diag.drop(columns=[drop_col])
        df_diag = df_diag.rename(columns={"roll_no": "Roll No", "name": "Name", "section": "Section", "stream": "Stream",
                                          "gender": "Gender", "result_status": "Result", "failed_subjects": "Failed Subjects"})
        if not df_diag.empty:
            sheet_name = f"Failure_Analysis{sheet_suffix}"
            df_diag.to_excel(writer, sheet_name=sheet_name, index=False)
            ws_diag = writer.sheets[sheet_name]
            num_cols = len(df_diag.columns)
            last_col = get_column_letter(num_cols)
            ws_diag.insert_rows(1)
            _write_title_row(ws_diag, f"FAILURE ANALYSIS - {class_display_label}{full_shift_suffix}", last_col, row=1)
            
            # Insert Subtitle
            ws_diag.insert_rows(2)
            _write_subtitle_row(ws_diag, class_display_label, last_col, row=2, exam_year=exam_year)
            
            # Insert Spacer
            ws_diag.insert_rows(3)
            ws_diag.row_dimensions[3].height = 6
            
            # Expand header to occupy rows 4 and 5
            ws_diag.insert_rows(5)
            
            for col_idx in range(1, num_cols + 1):
                # Merge R4:R5 for each column
                ws_diag.merge_cells(start_row=4, start_column=col_idx, end_row=5, end_column=col_idx)
                
                c4 = ws_diag.cell(row=4, column=col_idx)
                c4.fill = HEADER_FILL
                c4.font = HEADER_FONT
                c4.alignment = CENTER
                
                c5 = ws_diag.cell(row=5, column=col_idx)
                c5.fill = HEADER_FILL
                
                style_range_border(ws_diag, 4, col_idx, 5, col_idx, HEADER_BORDER)

            max_row = ws_diag.max_row
            if max_row > 5:
                # Data starts at 6
                _style_data_rows(ws_diag, 6, max_row, 1, num_cols, bold_first_col=False)
                
            ws_diag.freeze_panes = "A6"
            _auto_fit_columns(ws_diag)


def export_combined_report(output_path, data_x, data_xii, shift_label=None, exam_year="", school_name="", report_settings=None, sheets=None):


    
    with _workbook_writer(output_path) as writer:
        workbook = writer.book
        
        # 1. Combined School Summary
        summary_rows = []
        
        # Helper to extract all modes from the data block
        def add_summary_rows(data_block, prefix):
            nonlocal school_name
            if not data_block: return
            
            # The payload now has `kv_summary_rows` containing all modes
            multi_rows = data_block.get('kv_summary_rows', [])
            if not multi_rows:
                # Fallback to standard
                multi_rows = [{"mode_label": "Main 5 Subjects", "kv_summary": data_block.get('kv_summary', {})}]
            
            for m_row in multi_rows:
                m_label = m_row.get("mode_label", "Summary")
                kv_sum = m_row.get('kv_summary', {})
                if not kv_sum: continue
                
                local_summary = kv_sum.get('school_summary', {})
                if not school_name:
                    school_name = local_summary.get('school_name', '')
                
                breakdown = kv_sum.get('gender_breakdown', {})
                cats = [('Boys', 'M'), ('Girls', 'F'), ('Total', 'Total')]
                
                # Insert a standalone title row for the subset (handled in writer natively if we inject a dummy row, OR we just use label)
                for label, key in cats:
                    stats = breakdown.get(key, {})
                    row_data = stats.copy()
                    row_data['label'] = f"{prefix} [{m_label}] {label}"
                    row_data['fail'] = stats.get('fail', 0) + stats.get('essential_repeat', 0)
                    summary_rows.append(row_data)
                
                # Add a blank spacer dict to separate modes cleanly
                summary_rows.append({"label": ""})

        if data_x: add_summary_rows(data_x, "Class X")
        if data_xii: add_summary_rows(data_xii, "Class XII")
            
        shift_suffix = f" ({shift_label})" if shift_label and shift_label != "Select" else ""
        title = f"SCHOOL PROFICIENCY REPORT: {school_name or summary_rows[0].get('school_name', '') if summary_rows else ''}{shift_suffix}"
        if exam_year:
            title += f" — {exam_year}"
        
        format_version = "2025"
        if data_xii: format_version = data_xii.get('format_version', "2025")
        elif data_x: format_version = data_x.get('format_version', "2025")
        
        _create_formatted_summary_sheet(workbook, 'School_Summary', title, summary_rows, "Class X & XII", exam_year=exam_year, format_version=format_version)
        
        # 2. Results
        # For Class X: Subject Sheets have NO suffix (e.g. "041"), Index is "Index_Class_X"
        if data_x:
            _write_class_analysis_results(writer, data_x, "Class X", " (Class X)", "_X", shift_label, 
                                          index_name="Index_Class_X", subject_suffix="", exam_year=exam_year)
        # For Class XII: Subject Sheets have suffix (e.g. "041_XII") to avoid collision if codes overlap, Index is "Index_Class_XII"
        if data_xii:
            # Map stream_summary to stream_data if missing
            if 'stream_summary' in data_xii and 'stream_data' not in data_xii:
                 data_xii['stream_data'] = data_xii['stream_summary']
                 
            _write_class_analysis_results(writer, data_xii, "Class XII", " (Class XII)", "_XII", shift_label,
                                          index_name="Index_Class_XII", subject_suffix="_XII", exam_year=exam_year)
        keep_sheets(workbook, sheets)
        if not output_path:     # the same report as PDF
            return pdf_bytes(workbook, school_name, exam_year, report_settings, "Result analysis Class X and XII")
        finish_workbook(workbook, school_name, exam_year, report_settings)

