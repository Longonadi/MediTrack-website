from django.http import Http404, HttpResponse
from django.shortcuts import render
from django.utils import timezone

from audit.models import AuditLog
from audit.services import record
from core.permissions import require_capability

from .builders import REPORTS, Params
from .exporters import to_pdf, to_xlsx


@require_capability("reports.view")
def index(request):
    return render(request, "reports/index.html", {"reports": [(slug, title, desc) for slug, (_, title, desc, _) in REPORTS.items()]})


@require_capability("reports.view")
def show(request, slug):
    try:
        builder, _title, _desc, uses_range = REPORTS[slug]
    except KeyError:
        raise Http404("No such report")
    params = Params.from_request(request)
    report = builder(request.business, request.branch, params)
    fmt = request.GET.get("format", "")
    if fmt in ("xlsx", "pdf"):
        stamp = timezone.localdate().isoformat()
        if fmt == "xlsx":
            content = to_xlsx(report, request.business)
            ctype = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        else:
            content = to_pdf(report, request.business)
            ctype = "application/pdf"
        record(AuditLog.Action.REPORT_EXPORTED, f"Exported {report.title} ({report.period}) as {fmt.upper()}", request=request)
        resp = HttpResponse(content, content_type=ctype)
        resp["Content-Disposition"] = f'attachment; filename="meditrack-{slug}-{stamp}.{fmt}"'
        return resp
    return render(request, "reports/show.html", {
        "report": report, "params": params, "uses_range": uses_range, "slug": slug,
        "numeric": {"int", "money", "percent"},
    })
