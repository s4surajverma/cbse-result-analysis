import openpyxl
from openpyxl.styles import PatternFill, Font, Alignment, Border, Side
from openpyxl.worksheet.datavalidation import DataValidation
from openpyxl.utils import get_column_letter

def generate_student_template(file_path, session_str="", prefill_data=None):
    """
    Generates a formatted Excel template for Student Import with headers, styling, and dropdowns.
    prefill_data: Dict with keys 'CLASS_X', 'CLASS_XII'. Each value is a list of dicts:
                  {'roll_no', 'name', 'gender'}
    """
    try:
        wb = openpyxl.Workbook()
        
        # --- Helper for Styling ---
        fill_yellow = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
        fill_blue = PatternFill(start_color="8EA9DB", end_color="8EA9DB", fill_type="solid")
        font_bold = Font(bold=True)
        font_header_bold = Font(bold=True)
        thin_border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))
        
        def apply_header_style(ws, row_idx):
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=row_idx, column=col)
                cell.fill = fill_blue
                cell.font = font_header_bold
                cell.border = thin_border
                cell.alignment = Alignment(horizontal="center")

        def create_sheet(sheet_name, cols, exam_name):
            if sheet_name in wb.sheetnames:
                ws = wb[sheet_name]
            else:
                ws = wb.create_sheet(title=sheet_name)
            
            ws['A1'] = "CLASS:"
            ws['B1'] = sheet_name.replace("CLASS ", "")
            ws['B1'].fill = fill_yellow
            ws['B1'].font = font_bold
            
            ws['A2'] = "SESSION:"
            ws['B2'] = session_str
            ws['B2'].fill = fill_yellow
            ws['B2'].font = font_bold

            ws['A3'] = "EXAM NAME:"
            ws['B3'] = exam_name
            ws['B3'].fill = fill_yellow
            ws['B3'].font = font_bold
            
            ws['D2'] = "** Only 2000 students can be imported through this sheet."
            ws['D2'].font = Font(color="FF0000", bold=True, underline="single")

            for c_idx, col_name in enumerate(cols, 1):
                ws.cell(row=4, column=c_idx, value=col_name)
            
            apply_header_style(ws, 4)
            
            widths = [20, 30, 10, 10, 15, 15]
            for i, w in enumerate(widths):
                if i < len(cols):
                     ws.column_dimensions[get_column_letter(i+1)].width = w

            def create_strict_dv(formula):
                dv = DataValidation(type="list", formula1=formula, allow_blank=True)
                dv.error = 'Your entry is not in the list.'
                dv.errorTitle = 'Invalid Input'
                dv.errorStyle = 'stop'
                dv.showErrorMessage = True
                return dv

            dv_gender = create_strict_dv('"Boy,Girl"')
            ws.add_data_validation(dv_gender)
            dv_gender.add("C5:C2004")
            
            dv_section = create_strict_dv('"A,B,C,D,E,F"')
            ws.add_data_validation(dv_section)
            dv_section.add("D5:D2004")
            
            if sheet_name == "CLASS XII":
                dv_stream = create_strict_dv('"Science,Humanities,Commerce,Vocational"')
                ws.add_data_validation(dv_stream)
                dv_stream.add("E5:E2004")
                
                dv_shift = create_strict_dv('"1,2"')
                ws.add_data_validation(dv_shift)
                dv_shift.add("F5:F2004")
            else:
                dv_shift = create_strict_dv('"1,2"')
                ws.add_data_validation(dv_shift)
                dv_shift.add("E5:E2004")

            if prefill_data:
                p_key = sheet_name.replace(" ", "_")
                rows = prefill_data.get(p_key, [])
                if rows:
                    curr_row = 5
                    for r_data in rows:
                        ws.cell(row=curr_row, column=1, value=r_data.get('roll_no', ''))
                        ws.cell(row=curr_row, column=2, value=r_data.get('name', ''))
                        g = r_data.get('gender', '')
                        if g == 'M': g = 'Boy'
                        elif g == 'F': g = 'Girl'
                        ws.cell(row=curr_row, column=3, value=g)
                        curr_row += 1

        cols_x = ["CBSE Roll Number", "Name of the student", "Gender", "Section", "Shift (1/2)"]
        create_sheet("CLASS X", cols_x, "AISSE")
        
        cols_xii = ["CBSE Roll Number", "Name of the student", "Gender", "Section", "Stream", "Shift (1/2)"]
        create_sheet("CLASS XII", cols_xii, "AISSCE")

        if "Sheet" in wb.sheetnames:
            wb.remove(wb["Sheet"])
            
        wb.save(file_path)
        return True, "Template generated successfully."
        
    except Exception as e:
        return False, f"Failed to generate template: {str(e)}"

def generate_teacher_template(file_path):
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Teacher List"
        
        headers = ["Emp Code", "Teacher Name", "Designation", "Assigned Shift"]
        for col, h in enumerate(headers, 1):
            ws.cell(row=1, column=col, value=h)
            cell = ws.cell(row=1, column=col)
            cell.font = Font(bold=True, color="FFFFFF")
            cell.fill = PatternFill(start_color="4472C4", end_color="4472C4", fill_type="solid")
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = Border(left=Side(style='thin'), right=Side(style='thin'), top=Side(style='thin'), bottom=Side(style='thin'))

        ws.column_dimensions['A'].width = 15
        ws.column_dimensions['B'].width = 30
        ws.column_dimensions['C'].width = 20
        ws.column_dimensions['D'].width = 15

        dv_shift = DataValidation(type="list", formula1='"1,2"', allow_blank=True)
        dv_shift.error = 'Value must be 1 or 2. Leave blank for Both.'
        dv_shift.errorTitle = 'Invalid Shift'
        dv_shift.showErrorMessage = True
        ws.add_data_validation(dv_shift)
        dv_shift.add("D2:D1000")
            
        ws.append(["KV1001", "Dr. Amit Sharma", "PGT Physics", 1])
        ws.append(["KV1002", "Mrs. Sunita Verma", "TGT Maths", 2])
        
        wb.save(file_path)
        return True, "Teacher template generated."
    except Exception as e:
        return False, str(e)

def generate_mapping_template(file_path, class_level, subjects, classes):
    """classes: ordered [(shift, section)] — one row each."""
    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = f"{class_level} Mapping"
        
        ws['A1'] = f"Subject-Teacher Mapping for {class_level}"
        ws['A1'].font = Font(bold=True, size=14)
        
        instruction_text = "Instructions: For each Section and Shift, enter the Teacher's Employee Code or Name or Combination of Emp Code and Name or Name and Designation under the respective subject column. If two teachers share a section, write both names separated by a semicolon (;)."
        ws['A2'] = instruction_text
        ws['A2'].font = Font(italic=True, color="555555")
        # Estimate number of columns, at least span 5 to ensure it fits well
        span_cols = max(len(subjects) + 2, 5)
        ws.merge_cells(start_row=2, start_column=1, end_row=2, end_column=span_cols)
        
        ws['A3'] = "Section"
        ws['B3'] = "Shift"
        
        col_idx = 3
        # subjects is a list or dict? Desktop expected dict {code: name}.
        # Wait, if we pass it as a list of Subject objects or dicts, we need to adapt.
        # Let's say subjects is a dict {code: name}
        for sub_code, sub_name in subjects.items():
            header = f"{sub_name}\n({sub_code})"
            cell = ws.cell(row=3, column=col_idx, value=header)
            cell.alignment = Alignment(wrap_text=True, horizontal='center')
            cell.font = Font(bold=True)
            cell.fill = PatternFill(start_color="8EA9DB", end_color="8EA9DB", fill_type="solid")
            letter = get_column_letter(col_idx)
            ws.column_dimensions[letter].width = 30
            col_idx += 1
            
        row_idx = 4
        for shift, sec in classes:
            ws.cell(row=row_idx, column=1, value=sec)
            ws.cell(row=row_idx, column=2, value=shift)
            row_idx += 1
                
        wb.save(file_path)
        return True, "Mapping template generated."
    except Exception as e:
        return False, str(e)
