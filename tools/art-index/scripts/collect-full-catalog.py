"""Enumerate complete supported museum painting feeds, with resumable raw metadata."""
import concurrent.futures, json, os, pathlib, threading, time, urllib.error, urllib.parse, urllib.request
HERE=pathlib.Path(__file__).resolve().parent
RAW=HERE/'full-raw';RAW.mkdir(exist_ok=True)
REPORT=HERE/'full-collection-report.json'
lock=threading.Lock();next_requests={}
def get(url):
 # Met's firewall can block short bursts well below its documented API limit.
 # Pace ordinary public requests and stop the source on 403/429.
 source='met' if url.startswith('https://collectionapi.metmuseum.org/') else 'cleveland'
 interval=1.0 if source=='met' else .04
 for attempt in range(3):
  with lock:
   now=time.monotonic();next_request=next_requests.get(source,0)
   wait=max(0,next_request-now);next_requests[source]=max(next_request,now)+interval
  if wait:time.sleep(wait)
  try:
   request=urllib.request.Request(url,headers={'User-Agent':'ClassicalGallery-VisualIndex/2.0 (museum Open Access catalogue indexing)'})
   with urllib.request.urlopen(request,timeout=35) as response:return json.load(response)
  except Exception as error:
   if isinstance(error,urllib.error.HTTPError) and error.code in (403,404,410,429):raise
   if attempt==2:raise
   time.sleep(2*(attempt+1))
fields='id,title,creators,creation_date,creation_date_earliest,creation_date_latest,culture,technique,department,collection,type,share_license_status,images,url,updated_at,is_highlight'
base='https://openaccess-api.clevelandart.org/api/artworks/?'+urllib.parse.urlencode({'cc0':'','has_image':'1','type':'Painting','fields':fields,'limit':'400'})
cleveland_file=HERE/'full-cleveland.json';cleveland_error=None
try:
 first=get(base+'&skip=0');total=first['info']['total'];cma=first['data']
 for skip in range(400,total,400):
  page=get(base+'&skip='+str(skip));cma.extend(page['data'])
  print(json.dumps({'stage':'Cleveland metadata','received':len(cma),'total':total}),flush=True)
 unique=len({a['id'] for a in cma})
 if unique!=total:raise ValueError(f'Cleveland pagination returned {unique} unique records for {total} reported items')
 cleveland_file.write_text(json.dumps(cma),encoding='utf8')
except Exception as error:
 # Pagination can change while traversing. Never replace the last complete
 # snapshot with a partial or duplicate feed, and continue the Met scan.
 if not cleveland_file.exists():raise
 cleveland_error=str(error);cma=json.loads(cleveland_file.read_text(encoding='utf8'))
 print(json.dumps({'stage':'Cleveland metadata','result':'INCOMPLETE','error':cleveland_error,'cachedRecords':len(cma)}),flush=True)
MET='https://collectionapi.metmuseum.org/public/collection/'
departments=get(MET+'v1/departments')['departments'];all_ids=set();searches=[]
for department in departments:
 query={'hasImages':'true','medium':'Paintings','departmentId':department['departmentId'],'limit':500,'offset':0}
 page=get(MET+'v1.1/search?'+urllib.parse.urlencode(query));count=page['total']
 if count>10000:raise RuntimeError('Department requires further partitioning: '+str(department))
 ids=list(page.get('objectIDs') or [])
 for offset in range(500,count,500):
  query['offset']=offset;ids.extend(get(MET+'v1.1/search?'+urllib.parse.urlencode(query)).get('objectIDs') or [])
 assert len(set(ids))==count,(department,count,len(set(ids)))
 all_ids.update(ids);searches.append({'department':department['displayName'],'total':count})
 print(json.dumps({'stage':'Met enumeration','department':department['displayName'],'count':count,'uniqueIDs':len(all_ids)}),flush=True)
(HERE/'full-met-ids.json').write_text(json.dumps(sorted(all_ids)),encoding='utf8')
failures=[];completed=0
met_blocked=threading.Event()
metadata_deadline=min(time.time()+max(0,float(os.environ.get('ART_INDEX_METADATA_BUDGET_SECONDS','3600'))),
                      float(os.environ.get('ART_INDEX_RUN_DEADLINE','inf')))
stamp=HERE/'met-last-success.txt'
started=time.strftime('%Y-%m-%d',time.gmtime())
refresh_ok=True
retry_file=HERE/'met-retry.json'
pending=json.loads(retry_file.read_text()) if retry_file.exists() else {}
# Migrate the last incomplete scan. Spread its retries over four weekly runs.
if not retry_file.exists() and REPORT.exists():
 for failure in json.loads(REPORT.read_text()).get('metFailures',[]):
  key=str(failure['id'])
  if not (RAW/('met-'+key+'.json')).exists():
   pending[key]={'count':1,'after':time.time()+int(key)%4*6*86400}
refresh_ids=set()
if stamp.exists():
 try:
  updated=get(MET+'v1/objects?'+urllib.parse.urlencode({'metadataDate':stamp.read_text().strip()}))
  refresh_ids=set(updated.get('objectIDs') or []) & all_ids
 except Exception as error:
  refresh_ok=False
  if isinstance(error,urllib.error.HTTPError) and error.code in (403,429):met_blocked.set()
def object_record(id):
 target=RAW/('met-'+str(id)+'.json')
 retry=pending.get(str(id))
 if retry and retry['after']>time.time():return id,'Retry scheduled'
 if not retry and target.exists() and id not in refresh_ids:return id,None
 if met_blocked.is_set():return id,'Met API blocked; deferred until a later build'
 if time.time()>=metadata_deadline:return id,'Metadata time budget reached; deferred until a later build'
 try:
  record=get(MET+'v1/objects/'+str(id))
  target.write_text(json.dumps(record),encoding='utf8');return id,None
 except Exception as error:
  if isinstance(error,urllib.error.HTTPError) and error.code in (403,429):met_blocked.set()
  if met_blocked.is_set():return id,'Met API blocked; deferred until a later build'
  return id,str(error)
with concurrent.futures.ThreadPoolExecutor(max_workers=2) as executor:
 futures=[executor.submit(object_record,id) for id in sorted(all_ids)]
 for future in concurrent.futures.as_completed(futures):
  id,error=future.result()
  completed+=1
  if error:failures.append({'id':id,'error':error})
  if completed%250==0:print(json.dumps({'stage':'Met object metadata','done':completed,'total':len(all_ids),'failed':len(failures)}),flush=True)
next_pending={}
for failure in failures:
 key=str(failure['id']);message=failure['error']
 old=pending.get(key,{'count':0,'after':0})
 if message=='Retry scheduled' or 'deferred until a later build' in message:
  next_pending[key]=old
 else:
  count=old['count']+1
  days=28 if message.startswith(('HTTP Error 404:', 'HTTP Error 410:')) else min(56,6*2**min(count-1,4))
  next_pending[key]={'count':count,'after':time.time()+days*86400}
retry_file.write_text(json.dumps(next_pending,sort_keys=True),encoding='utf8')
report={'metRefreshOK':refresh_ok,'result':'PASS' if refresh_ok and not failures and not cleveland_error else 'INCOMPLETE','clevelandRecords':len(cma),
 'clevelandError':cleveland_error,'metEnumeratedIDs':len(all_ids),'metFailures':failures,'metDepartments':searches}
if refresh_ok:stamp.write_text(started,encoding='utf8')
REPORT.write_text(json.dumps(report,indent=2),encoding='utf8');print(json.dumps({k:v for k,v in report.items() if k!='metFailures'}|{'metFailureCount':len(failures),'metBlocked':met_blocked.is_set()}),flush=True)

