"""Read-only reconciliation of review keys against real catalogue identities."""
from collections import Counter, defaultdict
from decimal import Decimal, InvalidOperation
import hashlib
import json
import re
import unicodedata

KINDS = {'RAW_PURCHASED','UTILITY','PACKAGING','STOCKED_SEMI','ON_DEMAND_COMPONENT','FINISHED_MENU'}
METRIC = {'g':('mass',Decimal(1)),'kg':('mass',Decimal(1000)),
          'ml':('volume',Decimal(1)),'l':('volume',Decimal(1000)),'pc':('count',Decimal(1))}


def normalized(value):
    return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',value).strip().casefold())


def graph_digest(graph):
    return hashlib.sha256(json.dumps(graph,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()).hexdigest()


def analyze_graph(graph, catalogue=(), mappings=None, dispositions=None):
    mappings = mappings or {}
    dispositions=dispositions or {}
    for key in ['alternative_routes','modifier_candidates']:
        rows=graph.get(key,[])
        if not isinstance(rows,list) or len(rows)>1000 or any(not isinstance(row,dict) or any(not isinstance(value,(str,int,float,bool,type(None))) for value in row.values()) for row in rows):
            raise ValueError(f'{key} must contain bounded source review rows')
    menu_review=graph.get('menu_review')
    if menu_review is not None:
        if not isinstance(menu_review,dict) or not isinstance(menu_review.get('summary'),dict) or not isinstance(menu_review.get('configurations'),list) or len(menu_review['configurations'])>1000:
            raise ValueError('Invalid menu identity review snapshot')
        for row in menu_review['configurations']:
            if not isinstance(row,dict) or any(not isinstance(row.get(key),str) for key in ['menu_recipe_id','variant','source_menu_name','match_status']) or not isinstance(row.get('candidate_live_records'),list):
                raise ValueError('Invalid menu configuration review row')
            for candidate in row['candidate_live_records']:
                if not isinstance(candidate,dict) or any(not isinstance(candidate.get(key),str) for key in ['menu_variant_id','menu_name','variant_name','sku']) or not isinstance(candidate.get('price'),(str,int,float)):
                    raise ValueError('Invalid menu candidate identity')
    errors = []
    for key in ['items','formulas','inputs','menu_variants']:
        if not isinstance(graph.get(key),list) or len(graph[key]) > 10000:
            raise ValueError(f'{key} must be a bounded list')
        if any(not isinstance(row,dict) for row in graph[key]):
            raise ValueError(f'{key} contains a non-object row')
    items = {}; formulas = {}
    for key,rows,index in [('item_id',graph['items'],items),('formula_id',graph['formulas'],formulas)]:
        for row in rows:
            identity=row.get(key)
            if not isinstance(identity,str) or not identity or len(identity)>120:
                raise ValueError(f'Invalid {key}')
            if identity in index:
                raise ValueError(f'Duplicate review key: {identity}')
            index[identity]=row
    for row in items.values():
        if row.get('kind') not in KINDS or not isinstance(row.get('name'),str) or not row.get('name'):
            raise ValueError('Unknown material kind or missing name')
        if any(not isinstance(row.get(field,''),str) for field in ['base_unit','storage','status','source','notes']):
            raise ValueError('Material source fields must be strings')
    for row in formulas.values():
        if any(not isinstance(row.get(field,''),str) for field in ['output_item_id','source','status','import_allowed']):
            raise ValueError('Formula source fields must be strings')
    live = {row['id']:row for row in catalogue}
    names=defaultdict(list)
    for row in catalogue:
        names[normalized(row['name'])].append(row)
    groups=defaultdict(list)
    for key,row in items.items():
        groups[normalized(row['name'])].append(key)
    by_formula=defaultdict(list); where_used=defaultdict(set); edges=defaultdict(set)
    input_review=[]
    for index,row in enumerate(graph['inputs']):
        if any(not isinstance(row.get(field,''),str) for field in ['formula_id','input_item_id','unit','source_quantity','line_status']):
            raise ValueError('Formula input identifiers and original source wording must be strings')
        issues=[]; formula=formulas.get(row.get('formula_id')); item=items.get(row.get('input_item_id'))
        if not formula: issues.append('UNKNOWN_FORMULA')
        if not item: issues.append('UNKNOWN_INPUT_REVIEW_KEY')
        try:
            quantity=Decimal(str(row.get('quantity','')))
            if not quantity.is_finite() or quantity<=0: raise InvalidOperation
        except (InvalidOperation,ValueError):
            issues.append('QUANTITY_OR_VARIANT_REQUIRES_REVIEW')
        unit=str(row.get('unit','')).lower(); base=str((item or {}).get('base_unit','')).lower()
        if unit not in METRIC or base not in METRIC or METRIC.get(unit,(None,))[0]!=METRIC.get(base,(None,))[0]:
            issues.append('MEASURED_ITEM_CONVERSION_REQUIRED')
        if row.get('line_status')!='DRAFT_EXACT_INPUT': issues.append('SOURCE_LINE_REQUIRES_REVIEW')
        if item and row.get('input_kind')!=item['kind']: issues.append('INPUT_KIND_MISMATCH')
        reviewed={**row,'source_line_index':index,'csv_row_number':index+2,'issues':issues}
        input_review.append(reviewed);by_formula[row.get('formula_id')].append(reviewed)
        if formula and item:
            where_used[item['item_id']].add(formula['formula_id'])
            edges[formula['output_item_id']].add(item['item_id'])
        errors.extend({'source_line_index':index,'error':issue} for issue in issues)
    cycles=set(); visited=set()
    def visit(node,path):
        if node in path:
            cycles.update(path[path.index(node):]);return
        if node in visited:return
        visited.add(node)
        for child in edges.get(node,()):
            visit(child,(*path,node))
    for node in edges:visit(node,())
    item_review=[]
    for key,row in items.items():
        mapping=mappings.get(key);target=live.get(mapping.get('item_id')) if mapping else None
        mapped=bool(target and target.get('is_active',True) and mapping.get('base_unit_id')==target.get('base_unit_id') and mapping.get('material_kind')==target.get('material_kind')
            and mapping.get('sku')==target.get('sku') and mapping.get('name')==target.get('name') and mapping.get('track_stock')==target.get('track_stock'))
        candidates=names.get(normalized(row['name']),[])
        item_review.append({**row,'mapped_item_id':target['id'] if mapped else None,
            'review_disposition':dispositions.get(key,{}).get('disposition','unresolved'),
            'disposition_evidence':dispositions.get(key,{}).get('reason'),
            'mapping_status':'MAPPED_VERIFIED_ID' if mapped else ('STALE_MAPPING' if mapping else ('REVIEW_EXACT_NAME' if candidates else 'UNMATCHED')),
            'duplicate_name_candidates':[r['id'] for r in candidates],
            'package_same_name_keys':groups[normalized(row['name'])] if len(groups[normalized(row['name'])])>1 else [],
            'direct_formulas':sorted(where_used.get(key,())),
            'count_readiness':'USE_VERIFIED_ITEM' if mapped else 'PHYSICAL_OBSERVATION_AVAILABLE',
            'formula_activation_allowed':False})
    mapped_keys={r['item_id'] for r in item_review if r['mapped_item_id']}
    mapped_by_key={r['item_id']:r['mapped_item_id'] for r in item_review}
    for line in input_review:
        line.update({'canonical_item_id':mapped_by_key.get(line['input_item_id']),
            'converted_quantity_in_base_unit':None,'conversion_evidence':None,'approval_status':'SOURCE_REVIEW'})
    formula_review=[]
    for key,row in formulas.items():
        lines=by_formula.get(key,[])
        blockers=['OWNER_KITCHEN_APPROVAL_REQUIRED','MEASURED_YIELD_REQUIRED','SOURCE_MAPPING_VERIFICATION_REQUIRED']
        if row.get('import_allowed')!='YES':blockers.append('SOURCE_IMPORT_NOT_ALLOWED')
        if row.get('status','').startswith('HOLD'):blockers.append(row['status'])
        if row.get('output_item_id') not in items:blockers.append('UNKNOWN_OUTPUT_REVIEW_KEY')
        if row.get('output_item_id') not in mapped_keys:blockers.append('UNMAPPED_OUTPUT')
        if not lines:blockers.append('NO_FORMULA_INPUTS')
        if any(line['input_item_id'] not in mapped_keys for line in lines):blockers.append('UNMAPPED_INPUTS')
        if any(line['issues'] for line in lines):blockers.append('UNRESOLVED_QUANTITIES_OR_UNITS')
        duplicate_inputs=[k for k,n in Counter(line['input_item_id'] for line in lines).items() if n>1]
        if duplicate_inputs:blockers.append('DUPLICATE_OR_ALTERNATIVE_INPUT_LINES')
        if row['output_item_id'] in cycles:blockers.append('POTENTIAL_DEPENDENCY_CYCLE')
        formula_review.append({**row,'input_count':len(lines),'duplicate_input_keys':duplicate_inputs,'blockers':blockers,'activation_allowed':False,'inputs':lines})
    variant_review=[]
    for row in graph['menu_variants']:
        issues=[]
        if row.get('formula_id') not in formulas:issues.append('UNKNOWN_FORMULA')
        try:
            multiplier=Decimal(str(row.get('multiplier','')))
            if not multiplier.is_finite() or multiplier<=0:raise InvalidOperation
        except (InvalidOperation,ValueError):issues.append('INVALID_MULTIPLIER')
        variant_review.append({**row,'issues':issues,'publication_allowed':False})
    counts=Counter(row['kind'] for row in items.values())
    unused=[row['item_id'] for row in items.values() if row['kind']=='RAW_PURCHASED' and not where_used.get(row['item_id'])]
    missing=[row['item_id'] for row in items.values() if row['kind']=='STOCKED_SEMI' and not any(by_formula.get(f['formula_id']) for f in formulas.values() if f['output_item_id']==row['item_id'])]
    return {'sha256':graph_digest(graph),'summary':{**dict(counts),'review_items':len(items),'formula_headers':len(formulas),
        'bom_lines':len(graph['inputs']),'menu_variants':len(variant_review),'live_items':len(live),
        'mapped_items':len(mapped_keys),'exact_name_candidates':sum(bool(r['duplicate_name_candidates']) for r in item_review),
        'unmatched_items':sum(r['mapping_status']=='UNMATCHED' and r['review_disposition'] not in {'exclude_candidate','reference_only'} for r in item_review),
        'excluded_or_reference_candidates':sum(r['review_disposition'] in {'exclude_candidate','reference_only'} for r in item_review),
        'blocked_formulas':len(formulas),'line_errors':len(errors),'raw_no_direct_use':len(unused),
        'semi_without_formula_inputs':len(missing),'alternative_routes':len(graph.get('alternative_routes',[])),
        'modifier_candidates':len(graph.get('modifier_candidates',[]))},'items':item_review,'formulas':formula_review,
        'menu_variants':variant_review,'line_errors':errors,'raw_no_direct_use':unused,
        'semi_without_formula_inputs':missing,'potential_cycle_items':sorted(cycles),'stock_posted':False,'recipe_activated':False,
        'alternative_routes':graph.get('alternative_routes',[]),'modifier_candidates':graph.get('modifier_candidates',[]),
        'menu_review':graph.get('menu_review')}
