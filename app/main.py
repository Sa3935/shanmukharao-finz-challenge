import json
from pathlib import Path

from bson import ObjectId
from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates

from . import coa
from .classifier import classify, record_correction
from .db import ensure_indexes, mappings, transactions, uploads
from .ingestion import CANONICAL_FIELDS, ingest, read_source, suggest_mapping
from .pnl import PERIODS, account_detail, build_pnl
from .qbo import auth as qbo_auth
from .qbo.reconcile import reconcile
from .qbo.sync import sync_approved

app = FastAPI(title="Finz Challenge — BrightFix Accounting Pipeline")
templates = Jinja2Templates(directory=str(Path(__file__).parent / "templates"))
templates.env.filters["acct_name"] = coa.account_name
ensure_indexes()

_pending_uploads = {}  # filename -> bytes, between mapping step and confirm


def render(request, _template, **kw):
    kw["qbo_connected"] = qbo_auth.is_connected()
    return templates.TemplateResponse(request, _template, kw)


@app.get("/", response_class=HTMLResponse)
def home(request: Request):
    counts = {
        "classified": transactions.count_documents({"status": "classified"}),
        "flagged": transactions.count_documents({"status": "flagged"}),
        "duplicates": transactions.count_documents({"status": "duplicate"}),
        "approved": transactions.count_documents({"review.approved": True}),
        "synced": transactions.count_documents({"sync.status": "synced"}),
        "failed": transactions.count_documents({"sync.status": "failed"}),
    }
    return render(request, "upload.html", counts=counts, uploads=list(uploads.find().sort("at", -1)),
        fields=CANONICAL_FIELDS, mapping=None, columns=None, preview=None, filename=None)


@app.post("/upload", response_class=HTMLResponse)
async def upload(request: Request, file: UploadFile = File(...)):
    content = await file.read()
    df = read_source(file.filename, content)
    _pending_uploads[file.filename] = content
    saved = mappings.find_one({"columns": sorted(df.columns.tolist())})
    mapping = saved["mapping"] if saved else suggest_mapping(df.columns.tolist())
    return render(request, "upload.html", counts=None, uploads=[], fields=CANONICAL_FIELDS,
        mapping=mapping, columns=df.columns.tolist(),
        preview=df.head(5).to_dict("records"), filename=file.filename)


@app.post("/upload/confirm", response_class=HTMLResponse)
async def upload_confirm(request: Request, filename: str = Form(...)):
    form = await request.form()
    mapping = {f: form.get(f"map_{f}") for f, _, _ in CANONICAL_FIELDS if form.get(f"map_{f}")}
    content = _pending_uploads.pop(filename, None)
    if content is None:
        return RedirectResponse("/", status_code=303)
    df = read_source(filename, content)
    mappings.update_one({"columns": sorted(df.columns.tolist())},
                        {"$set": {"mapping": mapping}}, upsert=True)
    stats = ingest(filename, content, mapping)
    return render(request, "upload_result.html", stats=stats)


@app.get("/review", response_class=HTMLResponse)
def review(request: Request, status: str = "classified", month: str = "", q: str = ""):
    query = {}
    if status:
        query["status"] = status
    if month:
        query["txn_date"] = {"$gte": f"{month}-01", "$lte": f"{month}-31"}
    if q:
        query["description_norm"] = {"$regex": q.upper()}
    txns = list(transactions.find(query).sort("txn_date", 1))
    return render(request, "review.html", txns=txns, status=status, month=month, q=q,
        months=PERIODS, options=coa.pl_account_options())


@app.post("/review/{txn_id}")
async def review_update(txn_id: str, request: Request):
    form = await request.form()
    txn = transactions.find_one({"_id": ObjectId(txn_id)})
    account = form.get("account") or None
    txn_type = form.get("txn_type") or txn["classification"]["txn_type"]
    action = form.get("action")
    if action == "correct" and account:
        transactions.update_one({"_id": txn["_id"]}, {"$set": {
            "classification.account": account,
            "classification.txn_type": txn_type,
            "classification.confidence": 1.0,
            "classification.source": "manual",
            "classification.rationale": "Corrected by reviewer.",
            "review.approved": True, "review.reviewed_by_user": True}})
        record_correction(txn, txn_type, account)
    elif action == "approve":
        transactions.update_one({"_id": txn["_id"]}, {"$set": {
            "review.approved": True, "review.reviewed_by_user": True}})
    elif action == "unapprove":
        transactions.update_one({"_id": txn["_id"]}, {"$set": {"review.approved": False}})
    return RedirectResponse(request.headers.get("referer", "/review"), status_code=303)


@app.post("/review/bulk/approve-high-confidence")
def bulk_approve(request: Request):
    transactions.update_many(
        {"status": "classified", "classification.confidence": {"$gte": 0.9},
         "review.approved": False},
        {"$set": {"review.approved": True}})
    return RedirectResponse("/review", status_code=303)


@app.post("/reclassify")
def reclassify(request: Request):
    """Re-run the classifier on unapproved rows (picks up learned corrections)."""
    for t in transactions.find({"status": "classified", "review.reviewed_by_user": False}):
        cls = classify(t)
        transactions.update_one({"_id": t["_id"]}, {"$set": {
            "classification": cls,
            "review.approved": cls["confidence"] >= 0.95 and cls["source"] in ("rule", "learned")}})
    return RedirectResponse("/review", status_code=303)


@app.get("/pnl", response_class=HTMLResponse)
def pnl_view(request: Request):
    return render(request, "pnl.html", pnl=build_pnl())


@app.get("/pnl/detail/{account}", response_class=HTMLResponse)
def pnl_detail(request: Request, account: str, month: str = ""):
    txns = account_detail(account, month or None)
    return render(request, "pnl_detail.html", txns=txns, account=account, name=coa.account_name(account), month=month)


@app.get("/sync", response_class=HTMLResponse)
def sync_page(request: Request):
    pending = transactions.count_documents({
        "status": "classified", "review.approved": True,
        "sync.status": {"$in": ["not_synced", "failed"]}})
    failed = list(transactions.find({"sync.status": "failed"}))
    synced = transactions.count_documents({"sync.status": "synced"})
    return render(request, "sync.html", pending=pending, failed=failed, synced=synced, result=None)


@app.post("/sync/run", response_class=HTMLResponse)
def sync_run(request: Request):
    try:
        result = sync_approved()
    except Exception as e:  # noqa: BLE001
        result = {"error": str(e)}
    pending = transactions.count_documents({
        "status": "classified", "review.approved": True,
        "sync.status": {"$in": ["not_synced", "failed"]}})
    failed = list(transactions.find({"sync.status": "failed"}))
    synced = transactions.count_documents({"sync.status": "synced"})
    return render(request, "sync.html", pending=pending, failed=failed, synced=synced, result=result)


@app.get("/reconcile", response_class=HTMLResponse)
def reconcile_page(request: Request):
    try:
        rec = reconcile()
        err = None
    except Exception as e:  # noqa: BLE001
        rec, err = None, str(e)
    return render(request, "reconcile.html", rec=rec, error=err)


# ---- QBO OAuth ----
@app.get("/qbo/connect")
def qbo_connect():
    return RedirectResponse(qbo_auth.authorize_url())


@app.get("/qbo/callback")
def qbo_callback(code: str = "", realmId: str = "", state: str = ""):
    if code and realmId:
        qbo_auth.exchange_code(code, realmId)
    return RedirectResponse("/sync")
