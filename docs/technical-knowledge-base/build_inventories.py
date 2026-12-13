"""Generate source inventories for the GlassBox-BI handbook; read-only to app code."""
import ast
import csv
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
OUT = Path(__file__).resolve().parent
SOURCES = sorted(p for base in (ROOT / 'agents', ROOT / 'server', ROOT / 'public')
                 for p in base.rglob('*') if p.suffix in {'.py', '.js', '.html', '.css', '.sql'} and p.is_file())
DOC_TEXT = '\n'.join(p.read_text(encoding='utf-8', errors='replace') for p in OUT.glob('*.md'))


def write(name, fields, rows):
    with (OUT / name).open('w', newline='', encoding='utf-8') as handle:
        writer = csv.DictWriter(handle, fieldnames=fields)
        writer.writeheader()
        writer.writerows(rows)


functions, classes, parameters, apis, coverage, tests = [], [], [], [], [], []
for path in SOURCES:
    rel = path.relative_to(ROOT).as_posix()
    raw = path.read_text(encoding='utf-8-sig', errors='replace')
    section = rel.split('/')[1] if rel.startswith('agents/') else rel.split('/')[0]
    mentioned = rel in DOC_TEXT
    coverage.append({'file': rel, 'type': path.suffix, 'section': section,
                     'documentation_status': 'Partially documented' if mentioned else 'Not documented',
                     'note': 'Source cited in a chapter; detailed review still required.' if mentioned else
                             'Inventory only; no chapter citation found.'})
    if 'test' in path.name and path.suffix in {'.py', '.js'}:
        tests.append({'file': rel, 'execution': 'Not run', 'result': 'Unknown'})
    if path.suffix == '.py':
        tree = ast.parse(raw, filename=rel)
        for node in ast.walk(tree):
            if isinstance(node, ast.ClassDef):
                classes.append({'file': rel, 'line': node.lineno, 'class': node.name,
                                'bases': ', '.join(ast.unparse(b) for b in node.bases),
                                'docstring': (ast.get_docstring(node) or '').split('\n')[0]})
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                functions.append({'file': rel, 'line': node.lineno, 'function': node.name,
                                  'parameters': ', '.join(a.arg for a in node.args.args),
                                  'docstring': (ast.get_docstring(node) or '').split('\n')[0]})
                args = node.args.args
                defaults = node.args.defaults
                for arg, default in zip(args[-len(defaults):] if defaults else [], defaults):
                    parameters.append({'file': rel, 'line': node.lineno, 'function': node.name,
                                       'parameter': arg.arg, 'default_expression': ast.unparse(default),
                                       'documentation_status': 'Inventory only'})
        for match in re.finditer(r'@app\.(get|post|put|patch|delete)\("([^"]+)"\)', raw):
            apis.append({'layer': 'FastAPI', 'file': rel, 'line': raw.count('\n', 0, match.start()) + 1,
                         'method': match.group(1).upper(), 'path': match.group(2)})
    elif path.suffix == '.js':
        for match in re.finditer(r'\b(?:async\s+)?function\s+([A-Za-z_$][\w$]*)\s*\(', raw):
            functions.append({'file': rel, 'line': raw.count('\n', 0, match.start()) + 1,
                              'function': match.group(1), 'parameters': '', 'docstring': ''})
        for match in re.finditer(r'\b(?:const|let)\s+([A-Za-z_$][\w$]*)\s*=\s*(?:async\s*)?\([^)]*\)\s*=>', raw):
            functions.append({'file': rel, 'line': raw.count('\n', 0, match.start()) + 1,
                              'function': match.group(1), 'parameters': '', 'docstring': 'Arrow function'})
        for match in re.finditer(r'\brouter\.(get|post|put|patch|delete)\(\s*[\'\"]([^\'\"]+)', raw):
            apis.append({'layer': 'Express', 'file': rel, 'line': raw.count('\n', 0, match.start()) + 1,
                         'method': match.group(1).upper(), 'path': match.group(2)})
        for match in re.finditer(r'\bapp\.(get|post|put|patch|delete)\(\s*[\'\"]([^\'\"]+)', raw):
            if rel == 'server/server.js':
                apis.append({'layer': 'Express', 'file': rel, 'line': raw.count('\n', 0, match.start()) + 1,
                             'method': match.group(1).upper(), 'path': match.group(2)})

write('function_inventory.csv', ['file', 'line', 'function', 'parameters', 'docstring'], functions)
write('class_inventory.csv', ['file', 'line', 'class', 'bases', 'docstring'], classes)
write('parameter_inventory.csv', ['file', 'line', 'function', 'parameter', 'default_expression', 'documentation_status'], parameters)
write('api_inventory.csv', ['layer', 'file', 'line', 'method', 'path'], apis)
write('documentation_coverage_matrix.csv', ['file', 'type', 'section', 'documentation_status', 'note'], coverage)
previous_tests = {}
test_path = OUT / 'test_verification_results.csv'
if test_path.exists():
    with test_path.open(encoding='utf-8', newline='') as handle:
        previous_tests = {row['file']: row for row in csv.DictReader(handle)}
for row in tests:
    if row['file'] in previous_tests:
        row.update(execution=previous_tests[row['file']]['execution'],
                   result=previous_tests[row['file']]['result'])
write('test_verification_results.csv', ['file', 'execution', 'result'], tests)
print(f'{len(SOURCES)} source files; {len(classes)} classes; {len(functions)} extracted functions; '
      f'{len(parameters)} default parameters; {len(apis)} routes; {len(tests)} test files')
