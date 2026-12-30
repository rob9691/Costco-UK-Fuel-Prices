# Costco UK Fuel Prices - Rob Moore - MIT Licence
# Run by GitHub Actions; Flask is imported for compatibility, but no server is started.
import json
import os
from pathlib import Path
from datetime import datetime, timedelta, timezone
import server

output=Path(os.environ.get('SITE_OUTPUT','site'))
output.mkdir(parents=True,exist_ok=True)
# Restore last published snapshot when available to retain last known good data.
old_file=Path('previous-fuel-data.json')
if old_file.exists():
    try:
        previous=json.loads(old_file.read_text(encoding='utf-8'))
        for row in previous.get('rows',[]):
            name=row.get('location')
            if name in server.records:
                server.records[name].update(row)
    except (ValueError,OSError,TypeError) as error:
        print('Previous data unavailable:',error)
# Attempt discovery on daily run (02:00 UTC), as well as first-ever run.
if datetime.now(timezone.utc).hour==2:
    try:server.discover_new_stations()
    except Exception as error:print('Discovery failed:',error)
server.refresh_all()
with server.lock:
    payload={'rows':list(server.records.values()),**server.state}
# Static snapshots cannot reflect a running scraper; schedule is an estimate.
payload['running']=False
payload['next_run']=(datetime.now(timezone.utc)+timedelta(minutes=15)).isoformat()
payload['publication_note']='Next update is estimated; GitHub schedules may be delayed.'
(output/'fuel-data.json').write_text(json.dumps(payload,indent=2,ensure_ascii=False),encoding='utf-8')
print('Published',len(payload['rows']),'stations; OK:',sum(r.get('status')=='OK' for r in payload['rows']))
