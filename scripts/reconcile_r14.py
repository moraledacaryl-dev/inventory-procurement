#!/usr/bin/env python3
"""Read-only, reproducible R14 reconciliation. Emits review evidence, never import BOMs.

Usage: python scripts/reconcile_r14.py --package-dir PATH --snapshot PATH --output PATH
The snapshot is a restricted, sanitized export. Never commit that input.
"""
import argparse
import csv
import hashlib
import json
import re
import unicodedata
from collections import Counter
from pathlib import Path


def normalize(value):
    return ' '.join(re.findall(r'\w+',unicodedata.normalize('NFKC',value).casefold()))


def write_csv(path,rows):
    with path.open('w',encoding='utf-8',newline='') as stream:
        writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader();writer.writerows(rows)


def reconcile(package,snapshot,output):
    output.mkdir(parents=True,exist_ok=True)
    manifest=json.loads((package/'MANIFEST.json').read_text())
    for record in manifest['files']:
        assert hashlib.sha256((package/record['file']).read_bytes()).hexdigest()==record['sha256'],record['file']
    tables={name:list(csv.DictReader((package/name).open(encoding='utf-8-sig',newline=''))) for name in (
        'ingredient_master_review.csv','R14_formula_row_candidates.csv','R14_source_label_index.csv','recipe_reconciliation_queue.csv')}
    text=(package/'R14_page_text.txt').read_text()
    parts=re.split(r'===== PDF PAGE (\d+) =====',text)
    pages={int(parts[i]):parts[i+1] for i in range(1,len(parts),2)}
    assert set(pages)==set(range(1,343))
    items=snapshot['items']; units={row['id']:row for row in snapshot['units_of_measure']}
    curated=tables['ingredient_master_review.csv']
    alias_index={}
    for row in curated:
        aliases=[row['proposed_name']]+row['source_alias_hints'].split(';')
        # Shell eggs, liquid whole egg and yolks are separate physical products.
        if row['review_key_NOT_SKU']=='REVIEW-078':
            aliases=['Whole shell eggs']
        for alias in aliases:
            alias_index.setdefault(normalize(alias),set()).add(row['review_key_NOT_SKU'])
    noningredients={normalize(label) for label in (
        'APPROVED','BUY / CUT','cm','COOKED IN SAUCE','crosscut; 2.5 kg batch;',
        'day; raw frozen trial. No par-fry','days','freeze in ordinary heat-safe pouch','freeze unbreaded.',
        'g/kg 45–60 min; marinade 8 h;','Junior','Duo','Per order','Per order dry','Pinch','portion',
        'preferred; cooked-in-gravy','pressure 3/5/7 min + NR5.','raw breaded.','recovered; wrap raw for pilot.',
        'Sticks','Theoretical dough','To taste','treatment trial.','Coating pickup target')}
    intermediate_labels={normalize(label) for label in (
        'Atsuete oil','Atsuete oil/glaze allocation','Baked brownie','Base sauce','Batter','Braised Beef',
        'Bun dough / patty','Burger sauce','Butter toasting spread','Caramelized onion optional','Chicken sauce',
        'Cooked beef','Cooked chicken thigh','Cooked pork','Cooked tomato salsa','Dinner roll','Dip','Egg wash',
        'Filipino tomato dip','Frozen combined topping','Fudge sauce','Full-size bun','Garlic butter','Garlic mayo',
        'Garlic rice','Garlic spread','Gravy','Honey-calamansi butter','Honey-roasted cashews','Junior/Duo bun',
        'Loaf','Marinara','Master cheese sauce','Master concentrate','Master sauce','Meat sauce','Meatballs',
        'Milk bread bun (raw dough equiv.)','Milk bread roll, dough equiv.','Milk bread toast','Milk bread, two thick slices',
        'Mushroom topping','Patty from','Patty mixture','Pickle brine','Prepared sauce','Puree','Red sauce',
        'Rendered bacon fat','Roasted bell pepper','Sandwich roll','Sauce','Sautéed red bell pepper','Seasoning base',
        'Shiitake soaking liquid','Tartar / batch / cont.','Toasting spread','Vinaigrette','White sauce')}

    def disposition(label,page=0):
        norm=normalize(label)
        references=sorted(alias_index.get(norm,set()))
        existing=[item for item in items if normalize(item['name'])==norm]
        if norm in noningredients:return '',references,'NON_INGREDIENT_EXTRACTION','Instruction, status, size or yield label; retain source evidence but never create a SKU from this row'
        if len(existing)>1:return '',references,'AMBIGUOUS_EXISTING_ITEMS','Multiple exact normalized names; barcode and supplier-pack review required'
        if existing:return '',references,'EXISTING_NAME_CANDIDATE','Exact normalized name only; verify stable ID, product, barcode and supplier pack before mapping: '+existing[0]['id']
        if page>=281 and page<=288:return '',references,'SUPERSEDED_REFERENCE','Earlier A37 reference; R14 page 6 R05 has priority'
        if re.search(r'\bstock\b|\bbroth\b|\bcube\b',norm):
            return '',references,'KNORR_FORMULATION_REVIEW','Owner selects Knorr; verify exact product grams and water/dilution; do not map prepared broth weight to concentrate'
        if norm in intermediate_labels or re.search(r'\bshrimp oil\b|\broasted garlic\b|\bcaramelized onion\b|\bcooked rice\b|\bganache\b|\bdough\b|\bsauce portion\b|\bcooked meatball\b|\bpatty mix\b',norm):
            return '',references,'INTERMEDIATE_REVIEW','Use an actual stocked production output and measured yield; no raw/intermediate double deduction'
        if norm in {'water','potable water','pasta water','cooking water','rice cooking water'}:
            return '',references,'NON_STOCK_OR_PROCESS_INPUT_REVIEW','Keep formula water separate from stock concentrate; verify whether any purchased water SKU is physically stocked'
        if norm in {'egg','eggs','whole egg','whole eggs','beaten egg','eggs yolk','fresh egg yolk'}:
            return '',references,'EGG_FORM_REVIEW','Shell pieces, separated yolks and net edible recipe mass are distinct; measure edible yield, do not map grams directly to shell eggs'
        if re.search(r'\boptional\b|\btrial\b|\bstpp\b|\btrehalose\b|\bxanthan\b|\blecithin\b|\bsodium ascorbate\b|\bsodium citrate\b|\bgelpro\b',norm):
            return '',references,'OPTIONAL_OR_PENDING_TRIAL','No unconditional consumption or assumed on-hand; count only if physically observed'
        if len(references)==1:return '',references,'VERIFY_NEW_PHYSICAL_SKU','Curated alias candidate only; verify actual product and base unit before creating an item'
        if len(references)>1:return '',references,'AMBIGUOUS_CURATED_ALIAS','Keep product variants separate and inspect source table'
        return '',references,'UNRESOLVED_SOURCE_LABEL','Inspect full PDF context for ingredient/intermediate/noningredient/historical disposition; no automatic SKU creation'

    catalogue=[]
    for row in curated:
        label=row['proposed_name'];canonical,refs,status,reason=disposition(label)
        count_unit=row['suggested_base_unit']
        if row['review_key_NOT_SKU']=='REVIEW-078':
            count_unit='pc';reason='Correct curated shell-egg unit to piece; yolks/net recipe egg grams need separately measured edible yield'
        if row['review_key_NOT_SKU']=='REVIEW-203':
            count_unit='VERIFY';reason='Ice must be counted by actual measured mass/pack; do not infer frozen volume from ml'
        catalogue.append({**row,'reviewed_count_unit':count_unit,'canonical_item_id':canonical,
            'mapping_status':status,'reason':reason,'existing_name_candidates':';'.join(item['id'] for item in items if normalize(item['name'])==normalize(label)),
            'approval_status':'DRAFT_REVIEW','actual_pack_label':'','actual_location_id':'','actual_barcode':'','actual_cost':'','observed_on_hand':'',
            'import_action':'NONE_UNTIL_VERIFIED'})
    write_csv(output/'ingredient-reconciliation.csv',catalogue)

    rows=[]
    for number,row in enumerate(tables['R14_formula_row_candidates.csv'],1):
        page=int(row['pdf_page']); label=row['source_label'];canonical,refs,status,reason=disposition(label,page)
        heading=' '.join(line.strip() for line in pages[page].splitlines()[:12])
        ids=sorted(set(re.findall(r'\bA\d{2}\b',heading)))
        if any(recipe in {'A02','A20'} for recipe in ids):status='HOLD_ORIGINAL';reason='Original current kitchen recipe required; extracted numbers are not formula authority'
        revision='R14 current front section' if page<=32 else 'R14 preserved R12/R13 reference'
        rows.append({'source_row_id':f'FORMULA-{number:04}','source_label':label,'recipe_id':';'.join(ids),
            'revision':revision,'pdf_page':page,'canonical_item_id':canonical,'review_candidates':';'.join(refs),
            'mapping_status':status,'reason':reason,'quantity':'','source_unit':'','converted_quantity':'',
            'conversion_evidence':'NOT_VERIFIED_FROM_PDF','optional_flag':'REVIEW' if re.search(r'optional|trial',row['full_row_raw'],re.I) else 'UNKNOWN',
            'approval_status':'HOLD' if status=='HOLD_ORIGINAL' else 'DRAFT','raw_quantity_text':row['next_column_raw'],
            'source_line':row['extracted_line'],'full_row_raw':row['full_row_raw']})
    write_csv(output/'source-to-canonical-review.csv',rows)
    labels=[]
    for row in tables['R14_source_label_index.csv']:
        label=row.get('source_label') or next(iter(row.values()))
        canonical,refs,status,reason=disposition(label)
        labels.append({**row,'canonical_item_id':canonical,'review_candidates':';'.join(refs),'mapping_status':status,'reason':reason,'approval_status':'DRAFT'})
    write_csv(output/'all-source-label-dispositions.csv',labels)
    omissions=[{**row,'action':'Verify source context and actual product before adding to the curated count catalogue'} for row in labels if not row['review_candidates'] and row['mapping_status'] in {'UNRESOLVED_SOURCE_LABEL','EGG_FORM_REVIEW','INTERMEDIATE_REVIEW'}]
    write_csv(output/'catalogue-omissions-and-exceptions.csv',omissions)
    recipes=[]
    for row in tables['recipe_reconciliation_queue.csv']:
        rid=row['recipe_id']; matches=[]
        for page,body in pages.items():
            lead=' '.join(line.strip() for line in body.splitlines()[:12])
            if re.search(r'\b'+rid+r'\b',lead):matches.append(page)
        status='HOLD_ORIGINAL' if rid in {'A02','A20'} else 'DRAFT'
        reason='Verify exact table, units, measured yield, output SKU, product and POS variants; owner kitchen-test approval required'
        if rid in {'A34','A35','A36'}:reason+='; reconcile latest salad source'
        if rid in {'A42','A43'}:reason+='; Junior 1 x 75g patty, Duo 2 x same unit; 55g raw bun dough and 10g cheese are draft source inputs'
        if rid in {'A46','A47','A48','A49','A50'}:matches=[19,20,17,18]+matches;reason+='; preserve separate 9/12-inch variant rows, original dough, all five flavors'
        if rid=='A53':reason+='; R03 raw cake75g + separate ganache25g; frozen baked yield not established'
        if rid=='A56':reason+='; Cheesy Milk Bread replaces proposed corn muffins only; no historical deletion'
        recipes.append({**row,'approval_status':status,'pdf_pages':';'.join(map(str,sorted(set(matches)))),'canonical_recipe_id':'',
                        'live_pos_product_id':'','blocking_evidence':reason,'live_action':'NONE'})
    write_csv(output/'recipe-draft-register.csv',recipes)
    coverage=[]
    for page,body in pages.items():
        meaningful=[line.strip() for line in body.splitlines() if line.strip() and not line.strip().startswith(('HIDDEN OASIS','KITCHEN TRIAL'))]
        coverage.append({'pdf_page':page,'heading':' / '.join(meaningful[:3]),'text_characters':len(body),
                         'candidate_rows':sum(int(row['pdf_page'])==page for row in rows),
                         'verification':'source text indexed; quantities remain unverified and unapproved'})
    write_csv(output/'page-coverage.csv',coverage)
    summary={'source_checksums_verified':True,'pdf_text_pages':len(pages),'curated_rows':len(catalogue),
        'formula_rows':len(rows),'distinct_source_labels':len(labels),'recipe_ids':len(recipes),
        'production_snapshot_at':snapshot['evidence']['timestamp_utc'],'existing_items':len(items),
        'canonical_mappings_approved':0,'production_items_created':0,'stock_posted':0,'recipes_activated':0,
        'candidate_dispositions':dict(Counter(row['mapping_status'] for row in rows)),
        'scope_limit':'Coverage is complete for supplied review tables. Unresolved labels and zero-row formula pages remain explicit exceptions; this is not an approved complete BOM or a staff pilot.'}
    (output/'reconciliation-summary.json').write_text(json.dumps(summary,indent=2)+'\n')
    return summary


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--package-dir',type=Path,required=True);parser.add_argument('--snapshot',type=Path,required=True);parser.add_argument('--output',type=Path,required=True)
    args=parser.parse_args();print(json.dumps(reconcile(args.package_dir,json.loads(args.snapshot.read_text()),args.output),indent=2))
