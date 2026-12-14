"""Gera os dashboards do Grafana provisionados via ConfigMap (este diretório).

Proxmox (10347), kube-state-metrics (13332) e Speedtest (13665) vêm do grafana.com
com ajustes; Pi-hole e n8n são montados aqui. Pra regenerar:

    mkdir -p /tmp/dash && for id in 10347 13332 13665; do
      curl -sfL -o /tmp/dash/$id.json https://grafana.com/api/dashboards/$id/revisions/latest/download
    done
    python3 generate.py /tmp/dash .
"""
import json
import pathlib
import sys

DS = {"type": "prometheus", "uid": "victoriametrics"}


def fix_datasources(node):
    """Troca toda referência a datasource (input ${DS_*}, $datasource, nome) pelo VictoriaMetrics."""
    if isinstance(node, dict):
        for k, v in list(node.items()):
            if k == "datasource" and (isinstance(v, str) or (isinstance(v, dict) and v.get("type") in (None, "prometheus"))):
                node[k] = dict(DS)
            else:
                fix_datasources(v)
    elif isinstance(node, list):
        for x in node:
            fix_datasources(x)


def from_grafana_com(path, uid, title, replaces=(), var_queries=None, drop_vars=()):
    text = path.read_text()
    for old, new in replaces:
        assert old in text, (path.name, old)
        text = text.replace(old, new)
    d = json.loads(text)
    for k in ("__inputs", "__requires", "__elements"):
        d.pop(k, None)
    tl = d.get("templating", {}).get("list", [])
    d["templating"]["list"] = [v for v in tl if v.get("name") not in drop_vars]
    for v in d["templating"]["list"]:
        if var_queries and v.get("name") in var_queries:
            q = var_queries[v["name"]]
            v["query"] = {"query": q, "refId": "var"} if isinstance(v.get("query"), dict) else q
            v["definition"] = q
            v["current"] = {}
    fix_datasources(d)
    d.update(id=None, uid=uid, title=title)
    return d


# ── painéis próprios ────────────────────────────────────────────────────────
def tgt(expr, legend="", instant=False, ref="A"):
    return {"datasource": DS, "expr": expr, "legendFormat": legend, "instant": instant, "range": not instant, "refId": ref}


def stat(title, targets, x, y, w=4, h=4, unit="short", text_mode="value", decimals=None, color="fixed"):
    p = {"type": "stat", "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": targets,
         "fieldConfig": {"defaults": {"unit": unit, "color": {"mode": color, "fixedColor": "blue"}}, "overrides": []},
         "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "textMode": text_mode,
                     "colorMode": "value", "graphMode": "none", "justifyMode": "auto"}}
    if decimals is not None:
        p["fieldConfig"]["defaults"]["decimals"] = decimals
    return p


def ts(title, targets, x, y, w=12, h=8, unit="short", stack=False):
    return {"type": "timeseries", "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h}, "targets": targets,
            "fieldConfig": {"defaults": {"unit": unit, "custom": {"fillOpacity": 15, "lineWidth": 1, "showPoints": "never",
                                                                  "stacking": {"mode": "normal" if stack else "none"}}},
                            "overrides": []},
            "options": {"legend": {"displayMode": "table", "placement": "bottom", "calcs": ["lastNotNull", "max"]},
                        "tooltip": {"mode": "multi", "sort": "desc"}}}


def bars(title, expr, legend, x, y, w=12, h=10, unit="short"):
    return {"type": "bargauge", "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "targets": [tgt(expr, legend, instant=True)],
            "fieldConfig": {"defaults": {"unit": unit, "min": 0, "color": {"mode": "continuous-BlPu"}}, "overrides": []},
            "options": {"orientation": "horizontal", "displayMode": "gradient", "showUnfilled": True,
                        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}}


def pie(title, expr, legend, x, y, w=8, h=9):
    return {"type": "piechart", "title": title, "datasource": DS, "gridPos": {"x": x, "y": y, "w": w, "h": h},
            "targets": [tgt(f"{expr} > 0", legend, instant=True)],
            "fieldConfig": {"defaults": {"unit": "short"}, "overrides": []},
            "options": {"pieType": "donut", "legend": {"displayMode": "table", "placement": "right", "values": ["value", "percent"]},
                        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}}}


def dashboard(uid, title, panels, tags, variables=()):
    return {"id": None, "uid": uid, "title": title, "tags": tags, "timezone": "browser", "schemaVersion": 39,
            "refresh": "1m", "time": {"from": "now-24h", "to": "now"}, "editable": True, "panels": panels,
            "templating": {"list": list(variables)}}


def query_var(name, label, query):
    return {"name": name, "label": label, "type": "query", "datasource": DS, "query": {"query": query, "refId": "var"},
            "definition": query, "refresh": 2, "includeAll": False, "multi": False, "sort": 1, "current": {}}


def pihole():
    s = '{job="pihole"}'
    panels = [
        stat("Consultas hoje", [tgt(f"pihole_dns_queries_today{s}")], 0, 0),
        stat("Bloqueadas hoje", [tgt(f"pihole_ads_blocked_today{s}")], 4, 0),
        stat("% bloqueado", [tgt(f"pihole_ads_percentage_today{s}")], 8, 0, unit="percent", decimals=1),
        stat("Domínios na blocklist", [tgt(f"pihole_domains_blocked{s}")], 12, 0),
        stat("Clientes únicos", [tgt(f"pihole_unique_clients{s}")], 16, 0),
        stat("Domínios únicos", [tgt(f"pihole_unique_domains{s}")], 20, 0),
        ts("Consultas e bloqueios (acumulado do dia)", [tgt(f"pihole_dns_queries_today{s}", "consultas"),
                                                         tgt(f"pihole_ads_blocked_today{s}", "bloqueadas", ref="B")], 0, 4),
        ts("Respondidas do cache x encaminhadas", [tgt(f"pihole_queries_cached{s}", "cache"),
                                                  tgt(f"pihole_queries_forwarded{s}", "encaminhadas", ref="B")], 12, 4),
        bars("Domínios mais consultados", f"sort_desc(pihole_top_queries{s})", "{{domain}}", 0, 12),
        bars("Domínios mais bloqueados", f"sort_desc(pihole_top_ads{s})", "{{domain}}", 12, 12),
        pie("Tipos de consulta", f"pihole_querytypes{s}", "{{type}}", 0, 22, w=12),
        pie("Tipos de resposta", f"pihole_reply_types{s}", "{{status}}", 12, 22, w=12),
    ]
    return dashboard("homelab-pihole", "Pi-hole", panels, ["homelab", "dns"])


def n8n():
    s = '{job="n8n", instance="$instance"}'
    panels = [
        stat("Versão", [tgt(f"n8n_version_info{s}", "{{version}}", instant=True)], 0, 0, text_mode="name"),
        stat("Workflows ativos", [tgt(f"n8n_active_workflow_count{s}")], 4, 0),
        stat("Uptime", [tgt(f"time() - n8n_process_start_time_seconds{s}")], 8, 0, unit="s"),
        stat("Memória (RSS)", [tgt(f"n8n_process_resident_memory_bytes{s}")], 12, 0, unit="bytes"),
        stat("CPU", [tgt(f"rate(n8n_process_cpu_seconds_total{s}[5m])")], 16, 0, unit="percentunit", decimals=1),
        stat("Leader", [tgt(f"n8n_instance_role_leader{s}")], 20, 0),
        ts("CPU (1 = um core inteiro)", [tgt(f"rate(n8n_process_cpu_user_seconds_total{s}[5m])", "user"),
                                         tgt(f"rate(n8n_process_cpu_system_seconds_total{s}[5m])", "system", ref="B")],
           0, 4, unit="percentunit", stack=True),
        ts("Memória", [tgt(f"n8n_process_resident_memory_bytes{s}", "RSS"),
                       tgt(f"n8n_nodejs_heap_size_used_bytes{s}", "heap usado", ref="B"),
                       tgt(f"n8n_nodejs_heap_size_total_bytes{s}", "heap total", ref="C"),
                       tgt(f"n8n_nodejs_external_memory_bytes{s}", "external", ref="D")], 12, 4, unit="bytes"),
        ts("Event loop lag", [tgt(f"n8n_nodejs_eventloop_lag_p50_seconds{s}", "p50"),
                              tgt(f"n8n_nodejs_eventloop_lag_p90_seconds{s}", "p90", ref="B"),
                              tgt(f"n8n_nodejs_eventloop_lag_p99_seconds{s}", "p99", ref="C")], 0, 12, unit="s"),
        ts("Handles, requests e arquivos abertos", [tgt(f"n8n_nodejs_active_handles_total{s}", "handles"),
                                                    tgt(f"n8n_nodejs_active_requests_total{s}", "requests", ref="B"),
                                                    tgt(f"n8n_process_open_fds{s}", "fds abertos", ref="C")], 12, 12),
    ]
    return dashboard("homelab-n8n", "n8n", panels, ["homelab", "n8n"],
                     [query_var("instance", "Cluster", "label_values(n8n_version_info, instance)")])


def main():
    dl, out = pathlib.Path(sys.argv[1]), pathlib.Path(sys.argv[2])
    dashboards = {
        # pve-exporter: o vmagent central carimba instance=monitoring em tudo; o host do Proxmox fica em proxmox_host
        "proxmox.json": from_grafana_com(
            dl / "10347.json", "homelab-proxmox", "Proxmox",
            replaces=[(r'instance=\"$instance\"', r'proxmox_host=\"$instance\"')],
            var_queries={"instance": "label_values(pve_node_info, proxmox_host)"}),
        # kube-state-metrics: não existe label cluster; cada cluster k3s é um instance (dev, homolog, monitoring)
        "kube-state-metrics.json": from_grafana_com(
            dl / "13332.json", "homelab-kube-state-metrics", "Kubernetes (kube-state-metrics)",
            replaces=[(r'cluster=~\"$cluster\"', r'instance=~\"$cluster\"'),
                      # kube-state-metrics v2 juntou as métricas de request por recurso num label
                      ("kube_pod_container_resource_requests_cpu_cores{", r'kube_pod_container_resource_requests{resource=\"cpu\",'),
                      ("kube_pod_container_resource_requests_memory_bytes{", r'kube_pod_container_resource_requests{resource=\"memory\",')],
            var_queries={"cluster": "label_values(kube_node_info, instance)"},
            drop_vars=("datasource",)),
        "speedtest.json": from_grafana_com(dl / "13665.json", "homelab-speedtest", "Speedtest"),
        "pihole.json": pihole(),
        "n8n.json": n8n(),
    }
    total = 0
    for name, d in dashboards.items():
        data = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
        assert "${DS_" not in data and "${VAR_" not in data, name
        (out / name).write_text(data + "\n")
        total += len(data.encode())
        print(f"{name}: {len(data.encode())} bytes, {len(d['panels'])} painéis")
    print(f"total: {total} bytes")
    # o ConfigMap vai inteiro na annotation last-applied (limite 262144); deixa folga
    assert total < 200_000, total


if __name__ == "__main__":
    main()
