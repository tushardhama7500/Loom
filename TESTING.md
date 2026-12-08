# Manual testing with curl

Start the service first: `docker compose up --build` (API at http://localhost:8000).

The curls below are for Git Bash / macOS / Linux. PowerShell users: see the last section.
Every scenario uses its own `call_id`, so you can run them in any order and re-run them after changing the ids.

## 0. Health check

```bash
curl -s localhost:8000/health
```
Expect: `{"ok":true}`

## 1. Normal in-order flow

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"a1","call_id":"call_inorder","status":"initiated","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"a2","call_id":"call_inorder","status":"ringing","timestamp":"2024-01-15T10:00:05Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"a3","call_id":"call_inorder","status":"in-progress","timestamp":"2024-01-15T10:00:10Z","metadata":{"agent":"bot-1"}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"a4","call_id":"call_inorder","status":"completed","timestamp":"2024-01-15T10:05:00Z","metadata":{"duration":290}}'

curl -s localhost:8000/calls/call_inorder
```
Expect: each POST returns `{"result":"applied",...}`. The GET shows `"status":"completed"`, `"event_count":4`, and 4 events in history.

## 2. Out-of-order: completed arrives before in-progress

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"b3","call_id":"call_ooo","status":"completed","timestamp":"2024-01-15T10:05:00Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"b2","call_id":"call_ooo","status":"in-progress","timestamp":"2024-01-15T10:02:00Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"b1","call_id":"call_ooo","status":"initiated","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s localhost:8000/calls/call_ooo
```
Expect: status stays `"completed"` after the late events. History is ordered by event time: initiated, in-progress, completed.

## 3. Duplicate event

```bash
# first delivery
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"c1","call_id":"call_dup","status":"ringing","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

# same event_id delivered again
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"c1","call_id":"call_dup","status":"ringing","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s localhost:8000/calls/call_dup
```
Expect: first returns `"result":"applied"`, second returns `"result":"duplicate"` (still HTTP 202). GET shows `"event_count":1` and one event.

## 4. Late duplicate can't regress the state

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"d1","call_id":"call_regress","status":"ringing","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"d2","call_id":"call_regress","status":"completed","timestamp":"2024-01-15T10:05:00Z","metadata":{}}'

# redelivery of the old ringing event
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"d1","call_id":"call_regress","status":"ringing","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s localhost:8000/calls/call_regress
```
Expect: the third request returns `duplicate`; status is still `"completed"`.

## 5. Failed call

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"f2","call_id":"call_failed","status":"failed","timestamp":"2024-01-15T10:01:00Z","metadata":{"reason":"no-answer"}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"f1","call_id":"call_failed","status":"ringing","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

curl -s localhost:8000/calls/call_failed
```
Expect: status `"failed"` even though `ringing` arrived last.

## 6. Conflicting terminal events (completed vs failed)

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"g1","call_id":"call_conflict","status":"failed","timestamp":"2024-01-15T10:06:00Z","metadata":{}}'

curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"g2","call_id":"call_conflict","status":"completed","timestamp":"2024-01-15T10:05:00Z","metadata":{}}'

curl -s localhost:8000/calls/call_conflict
```
Expect: `"status":"completed"` (the earlier terminal event wins, regardless of arrival order).

## 7. Concurrent duplicates (Git Bash / Linux / macOS)

```bash
for i in $(seq 1 10); do
  curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
    -d '{"event_id":"h1","call_id":"call_race","status":"initiated","timestamp":"2024-01-15T10:00:00Z","metadata":{}}' &
done; wait
echo
curl -s localhost:8000/calls/call_race
```
Expect: exactly one `applied` and nine `duplicate` in the output; `"event_count":1`.

## 8. Naive timestamp (treated as UTC)

```bash
curl -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"i1","call_id":"call_naive","status":"initiated","timestamp":"2024-01-15T10:00:00","metadata":{}}'

curl -s localhost:8000/calls/call_naive
```
Expect: accepted; the stored timestamp is `2024-01-15T10:00:00Z`.

## 9. Validation errors (expect HTTP 422)

```bash
# unknown status
curl -s -i -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"v1","call_id":"call_bad","status":"bogus","timestamp":"2024-01-15T10:00:00Z","metadata":{}}'

# bad timestamp
curl -s -i -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"event_id":"v2","call_id":"call_bad","status":"ringing","timestamp":"yesterday","metadata":{}}'

# missing event_id
curl -s -i -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" \
  -d '{"call_id":"call_bad","status":"ringing","timestamp":"2024-01-15T10:00:00Z"}'
```

## 10. Unknown call (expect HTTP 404)

```bash
curl -s -i localhost:8000/calls/does_not_exist
```

## PowerShell

Quoting JSON inline is painful in PowerShell, so use this helper (use `curl.exe`, not the `curl` alias):

```powershell
function Send($eid, $cid, $status, $ts) {
  $body = @{event_id=$eid; call_id=$cid; status=$status; timestamp=$ts; metadata=@{}} | ConvertTo-Json -Compress
  $body | curl.exe -s -X POST localhost:8000/webhooks/events -H "Content-Type: application/json" -d "@-"
  ""
}

# scenario 2, out of order
Send "b3" "call_ooo_ps" "completed"   "2024-01-15T10:05:00Z"
Send "b2" "call_ooo_ps" "in-progress" "2024-01-15T10:02:00Z"
Send "b1" "call_ooo_ps" "initiated"   "2024-01-15T10:00:00Z"
curl.exe -s localhost:8000/calls/call_ooo_ps

# scenario 3, duplicate
Send "c1" "call_dup_ps" "ringing" "2024-01-15T10:00:00Z"
Send "c1" "call_dup_ps" "ringing" "2024-01-15T10:00:00Z"
curl.exe -s localhost:8000/calls/call_dup_ps
```
