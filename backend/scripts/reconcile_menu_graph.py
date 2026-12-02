"""Propose menu identity matches for review; never publish or rewrite prices."""
import argparse
import csv
from decimal import Decimal
import hashlib
import json
from pathlib import Path
import re
import unicodedata

# Explicit name-difference candidates, not assertions of culinary equivalence.
ALIASES={
    'A03':['Croquettes'],'A04':['Nachos'],'A06':['Fries'],
    'A16':['Parmesan Chicken (Breast)'],'A19':['Fried Chicken'],
    'A20':['Buffalo Wings','Garlic Parmesan Wings','Salted Egg Wings'],
    'A28':['Bangus'],'A30':['Garlic Butter Shrimp'],'A33':['Bangus'],
    'A34':['Caesar Salad'],'A37':['Aglio Olio'],'A39':['Carbonara'],
    'A42:DUO':['Duo Cheese Burger'],'A43:DUO':['Duo Mushroom Burger'],
    'A46':['Hawaiian Thin Crust'],'A47':['Pepperoni Thin Crust'],
    'A48':['Garden Veggie Thin Crust'],'A49':['Oasis Special Thin Crust'],
    'A50':['Four Cheese Thin Crust'],'A51':['Hazelnut Cheesecake','Oreo Cheesecake'],
}


def name(value):
    return re.sub(r'\s+',' ',unicodedata.normalize('NFKC',value).casefold().replace('&',' and ')).strip()


def variant(value,menu_name=''):
    compact=re.sub(r'[^a-z0-9]','',name(value))
    if compact in {'9','9inch'}:return '9_INCH'
    if compact in {'12','12inch'}:return '12_INCH'
    if compact in {'default','regular'}:
        return 'DUO' if name(menu_name).startswith('duo ') else 'DEFAULT'
    return compact.upper()


def reconcile(graph,live):
    items={r['item_id']:r for r in graph['items']};rows=[];used=set()
    for config in graph['menu_variants']:
        key=config['menu_recipe_id'];source=items[key];identity=f"{key}:{config['variant']}"
        exact=[r for r in live if name(r['menu_name'])==name(source['name']) or name(r['display_name'])==name(source['name'])]
        aliases=ALIASES.get(identity,ALIASES.get(key,[]))
        candidates=exact or [r for r in live if name(r['menu_name']) in {name(a) for a in aliases}]
        matching=[r for r in candidates if variant(r['variant_name'],r['menu_name'])==config['variant']]
        if matching:candidates=matching
        elif config['variant']!='DEFAULT':candidates=[]
        status='NO_EXISTING_MENU_CANDIDATE'
        if candidates:status='EXACT_NAME_REVIEW' if exact else 'EXPLICIT_ALIAS_REVIEW'
        if len(candidates)>1:status='AMBIGUOUS_SIZE_SAUCE_OR_TOPPING'
        if candidates and not any(r['menu_active'] and r['variant_active'] and r['pos_visible'] for r in candidates):status+='__CURRENTLY_INACTIVE'
        used.update(r['menu_variant_id'] for r in candidates)
        rows.append({**config,'source_menu_name':source['name'],'match_status':status,
            'candidate_count':len(candidates),'candidate_live_records':candidates,
            'recipe_activation_allowed':False,'price_action':'PRESERVE_CURRENT',
            'required_review':'Confirm exact live SKU, service portion, source/control version, selected modifiers and owner-tested BOM; multiply Junior/Duo exactly once'})
    dispositions=[{**r,'r15_candidate_for':';'.join(f"{row['menu_recipe_id']}:{row['variant']}" for row in rows if any(c['menu_variant_id']==r['menu_variant_id'] for c in row['candidate_live_records'])),
        'action':'PRESERVE_CURRENT__REVIEW_LINK_ONLY' if r['menu_variant_id'] in used else 'OUTSIDE_R15__PRESERVE_CURRENT'} for r in live]
    prices=[{key:r[key] for key in ['menu_item_id','menu_variant_id','sku','barcode','price','with_drink_price','menu_active','variant_active','pos_visible']} for r in sorted(live,key=lambda r:r['menu_variant_id'])]
    summary={'live_menu_products':len({r['menu_item_id'] for r in live}),'live_menu_variants':len(live),
        'active_sellable_variants':sum(bool(r['menu_active'] and r['variant_active'] and r['pos_visible']) for r in live),
        'source_configurations':len(rows),'one_candidate_configurations':sum(r['candidate_count']==1 for r in rows),
        'ambiguous_configurations':sum(r['candidate_count']>1 for r in rows),'no_candidate_configurations':sum(not r['candidate_count'] for r in rows),
        'live_variants_not_represented':sum(r['menu_variant_id'] not in used for r in live),
        'price_identity_sha256':hashlib.sha256(json.dumps(prices,sort_keys=True,separators=(',',':')).encode()).hexdigest(),
        'published_or_activated':0,'price_changes':0}
    return {'summary':summary,'configurations':rows,'live_dispositions':dispositions}


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('graph',type=Path);p.add_argument('snapshot',type=Path);p.add_argument('--output',type=Path,required=True);a=p.parse_args()
    result=reconcile(json.loads(a.graph.read_text()),json.loads(a.snapshot.read_text()));a.output.mkdir(parents=True,exist_ok=True)
    result['snapshot_sha256']=hashlib.sha256(a.snapshot.read_bytes()).hexdigest()
    (a.output/'menu-reconciliation.json').write_text(json.dumps(result,ensure_ascii=False,indent=2)+'\n')
    for filename,rows in [('menu-configuration-review.csv',result['configurations']),('live-menu-preservation.csv',result['live_dispositions'])]:
        with (a.output/filename).open('w',newline='',encoding='utf-8') as stream:
            writer=csv.DictWriter(stream,fieldnames=list(rows[0]),lineterminator='\n');writer.writeheader()
            for row in rows:writer.writerow({k:json.dumps(v,ensure_ascii=False) if isinstance(v,(list,dict)) else v for k,v in row.items()})
    print(json.dumps(result['summary'],indent=2))


if __name__=='__main__':main()
