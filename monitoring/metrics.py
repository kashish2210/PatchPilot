# monitoring metrics
import prometheus_client

# placeholders
RUNS_TOTAL = prometheus_client.Counter('patchpilot_runs_total', 'Total number of pipeline runs')
