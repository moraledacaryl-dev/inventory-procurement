"""Reconcile every supplied review record, without importing live stock/BOMs.

Usage: python scripts/reconcile_material_graph.py PACKAGE --snapshot SNAPSHOT --output DIR
"""
import argparse
from collections import Counter
import csv
import hashlib
import json
from pathlib import Path
import sys
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.services.material_graph_review import analyze_graph, graph_digest


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('package',type=Path)
    parser.add_argument('--snapshot',required=True,type=Path)
    parser.add_argument('--output',required=True,type=Path)
    parser.add_argument('--menu-review',type=Path)
    args=parser.parse_args();package=args.package;out=args.output;out.mkdir(parents=True,exist_ok=True)
    graph=json.loads((package/'inventory_graph.json').read_text())
    files={p.relative_to(package).as_posix():hashlib.sha256(p.read_bytes()).hexdigest() for p in sorted(package.rglob('*')) if p.is_file()}
    manifest=json.loads((package/'MANIFEST.json').read_text())
    csv_rows={p.name:list(csv.DictReader(p.open(encoding='utf-8-sig',newline=''))) for p in sorted(package.glob('*.csv'))}
    for filename,key in [('03_all_items.csv','items'),('04_formula_headers.csv','formulas'),('05_formula_inputs.csv','inputs'),('06_menu_variants.csv','menu_variants')]:
        if csv_rows[filename]!=[{k:str(v) if v is not None else '' for k,v in row.items()} for row in graph[key]]:raise ValueError(f'CSV/JSON discrepancy in {filename}')
    if csv_rows['01_raw_materials.csv']+csv_rows['02_semi_materials.csv'] != [r for r in graph['items'] if r['kind']!='FINISHED_MENU']:
        raise ValueError('Combined purchased/prepared CSVs differ from all-items graph')
    snapshot=json.loads(args.snapshot.read_text());report=analyze_graph(graph,snapshot['items'])
    for key in ['RAW_PURCHASED','UTILITY','PACKAGING','STOCKED_SEMI','ON_DEMAND_COMPONENT','FINISHED_MENU','formula_headers','bom_lines','menu_variants','raw_no_direct_use','semi_without_formula_inputs']:
        if report['summary'][key]!=manifest[key]:raise ValueError(f'Manifest discrepancy: {key}')
    uses={r['item_id']:set(r['direct_formulas']) for r in report['items']}
    for row in csv_rows['07_where_used.csv']:
        declared=set(filter(None,row['direct_formulas'].split(';')))
        if declared!=uses[row['item_id']] or int(row['direct_formula_count'])!=len(declared):
            raise ValueError(f'Where-used discrepancy: {row["item_id"]}')
    report['source_files']=files;report['csv_counts']={k:len(v) for k,v in csv_rows.items()}
    report['manifest']=manifest;report['live_snapshot_evidence']=snapshot['evidence']
    report['alternative_routes']=csv_rows['08_alternative_routes.csv'];report['modifier_candidates']=csv_rows['09_modifier_candidates.csv']
    report['summary']['alternative_routes']=len(report['alternative_routes'])
    report['summary']['modifier_candidates']=len(report['modifier_candidates'])
    bundle={**graph,'alternative_routes':report['alternative_routes'],'modifier_candidates':report['modifier_candidates'],
        'source_files_sha256':files,'source_graph_sha256':graph_digest(graph)}
    if args.menu_review:
        bundle['menu_review']=json.loads(args.menu_review.read_text())
    (out/'review-bundle.json').write_text(json.dumps(bundle,ensure_ascii=False,indent=2)+'\n')
    report['live_operational_counts']={key:len(value) for key,value in snapshot.items() if isinstance(value,list) and key!='roles'}
    report['live_roles']=snapshot['roles']
    report['source_semantic_findings']=[
        {'source':'IMG_6384.jpeg','finding':'Actual Carbonara has 4 egg yolks; keep separate from egg-free R14 route. The x2 heading and corrected Quickmelt amount need owner confirmation.'},
        {'source':'IMG_6386.jpeg','finding':'Garlic mayonnaise columns are not an exact 8x scale: 1/2 tsp salt becomes 3 tsp, 1/4 tsp pepper becomes 1 tsp, and 2 garlic cloves become 8. Preserve both; choose and weigh an actual control.'},
        {'source':'IMG_6388.jpeg','finding':'Buffalo catsup reads less than 1 cup (30 tsp), sauce less than 1 cup (15 tbsp), honey less than 1/4 cup; x5 equivalent x1 annotation unclear. Do not choose numeric amounts.'},
        {'source':'IMG_6383.jpeg','finding':'Actual patty uses 1200 g ground beef with spoon quantities; fat ratio, item-specific spoon conversions and measured patty yield remain unverified.'},
        {'source':'IMG_6385.jpeg','finding':'Actual Calamares uses 2 kg squid plus a marinade; drained raw-equivalent and prepared weights differ. Fine/rock salt SKU and actual pack must be confirmed.'},
        {'source':'Salad.pdf','finding':'Original control dressings are separate versions from trials. Approximate source yields and shelf lives are not measured production release evidence.'}]
    (out/'reconciliation.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
    def write(name,rows,fields):
        with (out/name).open('w',encoding='utf-8',newline='') as stream:
            writer=csv.DictWriter(stream,fieldnames=fields,lineterminator='\n',extrasaction='ignore');writer.writeheader()
            for row in rows:
                writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items() if k in fields})
    write('item-reconciliation.csv',report['items'],list(graph['items'][0])+['mapped_item_id','mapping_status','review_disposition','disposition_evidence','duplicate_name_candidates','package_same_name_keys','direct_formulas','count_readiness'])
    write('formula-readiness.csv',report['formulas'],list(graph['formulas'][0])+['input_count','duplicate_input_keys','blockers','activation_allowed'])
    write('formula-input-review.csv',[line for row in report['formulas'] for line in row['inputs']],list(graph['inputs'][0])+['source_line_index','csv_row_number','canonical_item_id','converted_quantity_in_base_unit','conversion_evidence','approval_status','issues'])
    write('menu-variant-review.csv',report['menu_variants'],list(graph['menu_variants'][0])+['issues','publication_allowed'])
    write('unused-purchased-candidates.csv',[r for r in report['items'] if r['item_id'] in report['raw_no_direct_use']],list(graph['items'][0]))
    write('missing-preparation-formulas.csv',[r for r in report['items'] if r['item_id'] in report['semi_without_formula_inputs']],list(graph['items'][0]))
    (out/'summary.json').write_text(json.dumps({**report['summary'],'formula_statuses':dict(Counter(r['status'] for r in graph['formulas'])),
        'line_issue_counts':dict(Counter(e['error'] for e in report['line_errors'])),'package_files_read':len(files),
        'potential_cycle_items':report['potential_cycle_items'],'csv_json_identical':True,'where_used_identical':True},indent=2)+'\n')
    print((out/'summary.json').read_text())


if __name__=='__main__':main()
