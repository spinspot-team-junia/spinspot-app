"""Scheduled job (Container Apps Job, every hour):
read the last 7 days of cycles from Table Storage, build the usage report,
save it to Blob Storage (latest.json + a dated copy kept by lifecycle rules)."""

import logging
import os
import sys

if os.environ.get("APPLICATIONINSIGHTS_CONNECTION_STRING"):
    from azure.monitor.opentelemetry import configure_azure_monitor

    configure_azure_monitor()

import machines  # noqa: E402
import report  # noqa: E402
import storage  # noqa: E402

logging.basicConfig(level=logging.INFO)
log = logging.getLogger("reporter")


def main():
    cycles = storage.recent_cycles(report.DAYS)
    data = report.build(cycles, machines.ROOMS)
    storage.save_report(data)
    log.info("Report saved: %s cycles over %s days", len(cycles), report.DAYS)
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception:
        log.exception("Report failed")
        sys.exit(1)
