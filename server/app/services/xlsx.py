"""
Книга Excel без сторонних библиотек: «Скачать» на дашборде (04.12.2026).

xlsx — это zip с XML внутри. Нам нужны листы с таблицами, жирная шапка,
деньги с пробелами и ширина столбцов — этого хватает, а openpyxl на
сервере заводить ради этого незачем.
"""
import io
import re
import zipfile
from xml.sax.saxutils import escape

# Знаки, которых в XML быть не может: с ними Excel книгу не откроет
_BAD = re.compile('[\x00-\x08\x0b\x0c\x0e-\x1f\ufffe\uffff]')

_STYLES = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
           '<styleSheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
           '<fonts count="2"><font><sz val="11"/><name val="Calibri"/></font>'
           '<font><b/><sz val="11"/><name val="Calibri"/></font></fonts>'
           '<fills count="3"><fill><patternFill patternType="none"/></fill><fill><patternFill patternType="gray125"/></fill>'
           '<fill><patternFill patternType="solid"><fgColor rgb="FFE8EEF7"/></patternFill></fill></fills>'
           '<borders count="1"><border/></borders><cellStyleXfs count="1"><xf/></cellStyleXfs>'
           '<cellXfs count="5"><xf/><xf fontId="1" fillId="2" applyFont="1" applyFill="1"/>'
           '<xf numFmtId="3" applyNumberFormat="1"/><xf fontId="1" applyFont="1"/>'
           '<xf numFmtId="3" fontId="1" applyNumberFormat="1" applyFont="1"/></cellXfs>'
           '<cellStyles count="1"><cellStyle name="Normal" xfId="0" builtinId="0"/></cellStyles></styleSheet>')


def _column(index):
    name = ''
    index += 1
    while index:
        index, rest = divmod(index - 1, 26)
        name = chr(65 + rest) + name
    return name


def _cell(ref, value, head=False, bold=False):
    if value is None or value == '':
        return ''
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return f'<c r="{ref}" s="{4 if bold else 2}"><v>{round(value, 2)}</v></c>'
    text = escape(_BAD.sub('', str(value)))[:32000]
    return f'<c r="{ref}" s="{1 if head else 3 if bold else 0}" t="inlineStr"><is><t xml:space="preserve">{text}</t></is></c>'


def _sheet(rows, bold_last):
    widths = {}
    out = []
    for number, row in enumerate(rows, 1):
        cells = []
        for index, value in enumerate(row):
            widths[index] = max(widths.get(index, 8), min(60, len(str(value if value is not None else '')) + 2))
            cells.append(_cell(f'{_column(index)}{number}', value, head=number == 1,
                               bold=bold_last and number == len(rows)))
        out.append(f'<row r="{number}">{"".join(cells)}</row>')
    cols = ''.join(f'<col min="{i + 1}" max="{i + 1}" width="{w}" customWidth="1"/>' for i, w in sorted(widths.items()))
    return ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main">'
            '<sheetViews><sheetView workbookViewId="0"><pane ySplit="1" topLeftCell="A2" activePane="bottomLeft" state="frozen"/>'
            f'</sheetView></sheetViews>{"<cols>" + cols + "</cols>" if cols else ""}'
            f'<sheetData>{"".join(out)}</sheetData></worksheet>')


def book(sheets):
    """
    sheets — [(название листа, строки, последняя строка — итог)]. Первая
    строка листа — шапка. Возвращает байты .xlsx.
    """
    names, used = [], set()
    for title, _rows, _bold in sheets:
        name = re.sub(r'[\[\]:*?/\\]', ' ', title)[:31] or 'Лист'
        while name in used:
            name = name[:29] + ' 2'
        used.add(name)
        names.append(name)
    count = range(1, len(sheets) + 1)
    main = 'http://schemas.openxmlformats.org/'
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, 'w', zipfile.ZIP_DEFLATED) as z:
        z.writestr('[Content_Types].xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<Types xmlns="{main}package/2006/content-types">'
                   '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
                   '<Default Extension="xml" ContentType="application/xml"/>'
                   '<Override PartName="/xl/workbook.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet.main+xml"/>'
                   '<Override PartName="/xl/styles.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.styles+xml"/>'
                   + ''.join(f'<Override PartName="/xl/worksheets/sheet{i}.xml" ContentType="application/vnd.openxmlformats-officedocument.spreadsheetml.worksheet+xml"/>' for i in count)
                   + '</Types>')
        z.writestr('_rels/.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<Relationships xmlns="{main}package/2006/relationships">'
                   f'<Relationship Id="rId1" Type="{main}officeDocument/2006/relationships/officeDocument" Target="xl/workbook.xml"/></Relationships>')
        z.writestr('xl/workbook.xml', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<workbook xmlns="{main}spreadsheetml/2006/main" xmlns:r="{main}officeDocument/2006/relationships"><sheets>'
                   + ''.join(f'<sheet name="{escape(n, {chr(34): "&quot;"})}" sheetId="{i}" r:id="rId{i}"/>' for i, n in zip(count, names))
                   + '</sheets></workbook>')
        z.writestr('xl/_rels/workbook.xml.rels', '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
                   f'<Relationships xmlns="{main}package/2006/relationships">'
                   + ''.join(f'<Relationship Id="rId{i}" Type="{main}officeDocument/2006/relationships/worksheet" Target="worksheets/sheet{i}.xml"/>' for i in count)
                   + f'<Relationship Id="rId{len(sheets) + 1}" Type="{main}officeDocument/2006/relationships/styles" Target="styles.xml"/></Relationships>')
        z.writestr('xl/styles.xml', _STYLES)
        for i, (_title, rows, bold) in zip(count, sheets):
            z.writestr(f'xl/worksheets/sheet{i}.xml', _sheet([list(r) for r in rows], bold))
    return buffer.getvalue()
