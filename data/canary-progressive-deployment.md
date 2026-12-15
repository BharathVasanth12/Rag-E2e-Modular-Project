# Canary Progressive Deployment Strategy

## 1. Overview

A canary deployment releases a new application version to a small slice of traffic first, measures how it behaves, and only then promotes it to everyone. Flagger implements this as a control loop on top of Istio: it gradually shifts traffic to the new version (the *canary*) while evaluating KPIs such as:

- HTTP request success rate
- Request average duration
- Pod health

Based on the analysis, the canary is either **promoted** or **aborted (rolled back)**. In the examples below the generic application name `podinfo` is used for the Deployment, Service and Canary objects.

---

## 2. How It Works Under the Hood

At any point in time the application is represented by two sets of pods and three Services.

### Pods / Deployments

| Object | Role |
|---|---|
| `podinfo-primary` | The **live** deployment. Serves all production/end-user traffic. |
| `podinfo` | The **canary** deployment. Scaled to 0 when idle; scaled up when a new revision is detected. |

### Services

| Service | Selector | Purpose |
|---|---|---|
| `podinfo` | `app=podinfo-primary` | Entry point used by clients; routes to primary |
| `podinfo-primary` | `app=podinfo-primary` | Primary pods |
| `podinfo-canary` | `app=podinfo` | Canary pods |

These Services do **not** change when a new deployment is triggered. Only the traffic weights in the Istio VirtualService change.

### Lifecycle

1. A new version (new image / spec) is deployed to the `podinfo` Deployment.
2. Flagger detects the new revision and scales up the canary pods.
3. When the canary pods are healthy, Flagger starts the analysis. The Flagger **loadtester** generates traffic against `podinfo-canary`.
4. Traffic weight to the canary is increased step by step (`stepWeight`) up to `maxWeight`, as long as metrics stay within thresholds.
5. Metrics are collected through a **MetricTemplate** (e.g. a Prometheus query, visualised in Grafana). If a threshold is breached more than `threshold` times, the canary is aborted and traffic returns to primary.
6. When the analysis completes successfully, an optional **confirm-promotion** gate waits for a manual (or automated) approval.
7. After approval, the canary pod spec is **copied to `podinfo-primary`**, which performs a rolling update to the new version.
8. All traffic is routed back to primary, and the canary deployment is **scaled down to zero**. `podinfo-primary` now runs the latest application version.

```
        ┌──────────── Istio VirtualService ────────────┐
Users ─►│  weight: (100 - x)%        weight: x%        │
        └──────┬───────────────────────────┬───────────┘
               ▼                           ▼
        podinfo-primary              podinfo (canary)
        (current version)            (new version)
               ▲                           ▲
               └──── Flagger control loop ─┘
                  analyse metrics → advance / abort → promote
```

---

## 3. Canary Resource Example

```yaml
apiVersion: flagger.app/v1beta1
kind: Canary
metadata:
  name: podinfo
spec:
  targetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: podinfo
  service:
    port: 9898
  analysis:
    interval: 1m          # how often analysis runs
    threshold: 10         # max failed checks before rollback
    maxWeight: 50         # max % of traffic routed to canary
    stepWeight: 5         # traffic increment per interval
    metrics:
      - name: request-success-rate
        thresholdRange:
          min: 99         # at least 99% success
        interval: 1m
      - name: request-duration
        thresholdRange:
          max: 500        # max 500 ms
        interval: 1m
    webhooks:
      - name: load-test
        url: http://flagger-loadtester.test/
        metadata:
          cmd: "hey -z 1m -q 10 -c 2 http://podinfo-canary.test:9898/"
      - name: "promotion gate"
        type: confirm-promotion
        url: http://flagger-loadtester.test/gate/approve
```

### Key parameters

| Parameter | Meaning |
|---|---|
| `interval` | Frequency of each analysis step and traffic increment |
| `threshold` | Number of failed metric checks tolerated before rollback |
| `stepWeight` | Percentage added to canary traffic each step |
| `maxWeight` | Highest traffic percentage the canary receives before promotion |
| `metrics` | KPIs evaluated each interval (success rate, duration, custom) |
| `webhooks` | Load tests, acceptance tests, and gates (`confirm-promotion`) |

**Timing example:** with `interval: 1m`, `stepWeight: 5`, `maxWeight: 50`, the canary goes 5 → 10 → … → 50, which takes about 10 minutes of analysis before promotion.

---

## 4. Enabling Canary in a Helm-Based Setup

1. Create `deployment.yaml`:

   ```yaml
   # charts/subchart/templates/deployment.yaml
   {{ include "common.deployment.tpl" . }}
   ```

2. Create `canary.yaml`:

   ```yaml
   # charts/subchart/templates/canary.yaml
   {{ include "common.canary.tpl" . }}
   ```

3. Create a **MetricTemplate** (see next section).
4. Update the Jenkinsfile:

   ```groovy
   standardPipeline {
       clusterType = "kubernetes"
       helmCommand = "helm3"
       rollingUpgrade = true
   }
   ```

5. Supply inputs via `values.yaml` (Deployment, Service, Canary parameters).

### Istio mTLS (helm-template 3.2.23+)

```yaml
service:
  tlsMode: ISTIO_MUTUAL   # enable mutual TLS
  # tlsMode: DISABLE      # default
```

---

## 5. Metric Analysis

### 5.1 Custom MetricTemplate (Prometheus)

```yaml
apiVersion: flagger.app/v1beta1
kind: MetricTemplate
metadata:
  name: podinfo-error-rate
  namespace: test
spec:
  provider:
    type: prometheus
    address: http://prometheus-server.monitoring.svc.cluster.local:80
  query: |
    100 -
    (sum(rate(istio_requests_total{destination_service="podinfo-canary.test.svc.cluster.local", response_code=~"5.*"}[30s]))
    /
    sum(rate(istio_requests_total{destination_service="podinfo-canary.test.svc.cluster.local"}[30s]))
    * 100)
```

### 5.2 Referencing it from the Canary

```yaml
metrics:
  - name: "error-rate"
    templateRef:
      name: podinfo-error-rate
      namespace: test
    thresholdRange:
      min: 80          # e.g. require >= 80% success
    interval: 15s
webhooks:
  - name: load-test
    url: http://flagger-loadtester.test/
    timeout: 5s
    metadata:
      cmd: "hey -z 2m -q 10 -c 2 http://podinfo-canary.test:9898/"
```

With Helm values:

```yaml
analysis:
  skip: false
  interval: "1m"
  threshold: 3

metricsFile:
  name: analysis-metrics.yaml
```

> The loadtester above generates synthetic traffic. Applications can replace it with their own tests.

---

## 6. Session Affinity (Canary + Cookie-Based Routing)

Pure weight-based routing means a user could hit the new version, then land on the old one on the next request. Session affinity combines canary with A/B-style cookie routing: once a user is routed to the new version, they stay there (Istio only).

```yaml
analysis:
  interval: 1m
  threshold: 10
  maxWeight: 50
  stepWeight: 2

virtualservice:
  appname: podinfo
  name: ingressgateway
  rewriteuri: /
  stickiness: enable

DestinationRule:
  persistence: enable
```

- The cookie name defaults to `COBALT_SESSION_ID` (override via `DestinationRule.consistentHashUser`).
- During a canary run, canary-routed responses carry: `Set-Cookie: COBALT_SESSION_ID=<random>; Max-Age=21600`
- After the run completes: `Set-Cookie: COBALT_SESSION_ID=<random>; Max-Age=-1` (client deletes the cookie).
- A new run issues new cookies to canary-routed requests.

---

## 7. Scaling the Pods

Autoscaling is based on CPU and/or memory via an HPA (add `hpa.yaml` to templates).

| Parameter | Description |
|---|---|
| `deployment.replicaCount` | Minimum pods (must be less than `maxReplicas`) |
| `deployment.maxReplicas` | Maximum pods (default 4) |
| `hpa.memory` | Average memory (default 300Mi) |
| `hpa.cpu` | CPU utilisation % (default 50) |

---

## 8. Walkthrough: Observing a Canary Release

Namespace `test` is used throughout.

### 8.1 Before a new deployment (steady state)

```bash
$ kubectl get canary -n test
NAME      STATUS        WEIGHT   LASTTRANSITIONTIME
podinfo   Initialized   0        2023-05-31T07:09:33Z

$ kubectl get deploy -n test -o wide
NAME             READY   UP-TO-DATE   AVAILABLE   CONTAINERS   IMAGES
podinfo          0/0     0            0           podinfo      repo/podinfo:v-5df38c04-69
podinfo-primary  2/2     2            2           podinfo      repo/podinfo:v-5df38c04-69

$ kubectl get pods -n test
NAME                               READY   STATUS    RESTARTS
podinfo-primary-5f65b9c76f-7g5qn   2/2     Running   0
podinfo-primary-5f65b9c76f-fv6mj   2/2     Running   0

$ kubectl get service -n test -o wide
NAME              TYPE        PORT(S)    SELECTOR
podinfo           ClusterIP   9898/TCP   app=podinfo-primary
podinfo-canary    ClusterIP   9898/TCP   app=podinfo
podinfo-primary   ClusterIP   9898/TCP   app=podinfo-primary
```

Only primary pods run; the canary Deployment is at 0/0 on the same image.

### 8.2 New deployment triggered

Canary moves from `Initialized` to `Progressing` and the canary Deployment scales up with the new image:

```bash
$ kubectl get deploy -n test -o wide
NAME             READY   UP-TO-DATE   AVAILABLE   IMAGES
podinfo          0/2     2            0           repo/podinfo:v-a46fbd2b-71   # new
podinfo-primary  2/2     2            2           repo/podinfo:v-5df38c04-69   # old

$ kubectl get pods -n test
NAME                               READY   STATUS
podinfo-5b86fdbccb-nz6p7           1/2     Running    # canary, starting
podinfo-5b86fdbccb-w42s6           1/2     Running
podinfo-primary-5f65b9c76f-7g5qn   2/2     Running
podinfo-primary-5f65b9c76f-fv6mj   2/2     Running
```

The Services are unchanged.

### 8.3 Canary pods ready

```bash
$ kubectl get deploy -n test -o wide
podinfo          2/2   2   2   repo/podinfo:v-a46fbd2b-71
podinfo-primary  2/2   2   2   repo/podinfo:v-5df38c04-69

$ kubectl get endpoints -n test -o wide
NAME              ENDPOINTS
podinfo           100.96.113.32:9898,100.96.77.55:9898    # primary pod IPs
podinfo-canary    100.96.113.33:9898,100.96.77.57:9898    # canary pod IPs
podinfo-primary   100.96.113.32:9898,100.96.77.55:9898
```

Service selectors map to the right pods, and canary endpoints match the canary pod IPs.

### 8.4 Progressive traffic shifting

```bash
$ kubectl get canary podinfo -n test -o wide -w
NAME      STATUS        WEIGHT   FAILEDCHECKS   INTERVAL   STEPWEIGHT   MAXWEIGHT   LASTTRANSITIONTIME
podinfo   Initialized   0        0              1m         10           40          05:14:33Z
podinfo   Progressing   0        0              1m         10           40          05:27:33Z
podinfo   Progressing   10       0              1m         10           40          05:28:33Z
podinfo   Progressing   20       0              1m         10           40          05:29:33Z
podinfo   Progressing   30       0              1m         10           40          05:30:33Z
podinfo   Progressing   40       0              1m         10           40          05:31:33Z
podinfo   Promoting     0        0              1m         10           40          05:32:33Z
podinfo   Finalising    0        0              1m         10           40          05:35:33Z
podinfo   Succeeded     0        0              1m         10           40          05:36:32Z
```

| Status | Meaning |
|---|---|
| `Initialized` | Idle; primary serving all traffic |
| `Progressing` | Load test + analysis running; weight increasing each interval |
| `Promoting` | Analysis passed and confirm-promotion approved; canary spec being copied to primary |
| `Finalising` | Primary updated; all traffic routed back to primary |
| `Succeeded` | Promotion complete; canary scaled to zero |
| `Failed` | Failed checks exceeded `threshold`; rolled back to primary |

### 8.5 Promotion

Primary begins a rolling update to the new image:

```bash
$ kubectl get deploy -n test -o wide
podinfo          2/2   2   2   repo/podinfo:v-a46fbd2b-71
podinfo-primary  2/2   1   2   repo/podinfo:v-a46fbd2b-71   # 1 of 2 updated
```

After the rollout finishes, the canary is scaled down and primary holds the new version:

```bash
$ kubectl get deploy -n test -o wide
podinfo          0/0   0   0   repo/podinfo:v-a46fbd2b-71
podinfo-primary  2/2   2   2   repo/podinfo:v-a46fbd2b-71

$ kubectl get endpoints -n test -o wide
podinfo           100.96.113.35:9898,100.96.77.60:9898
podinfo-canary    <none>
podinfo-primary   100.96.113.35:9898,100.96.77.60:9898
```

### 8.6 Flagger logs

```bash
kubectl logs -l app.kubernetes.io/instance=flagger -n flagger -f | grep podinfo
```

Typical sequence:

```
New revision detected! Scaling up podinfo.test
Starting canary analysis for podinfo.test
Advance podinfo.test canary weight 10
Advance podinfo.test canary weight 20
Advance podinfo.test canary weight 30
Advance podinfo.test canary weight 40
Confirm-promotion check acceptance-test passed
Copying podinfo.test template spec to podinfo-primary.test
podinfo-primary.test not ready: waiting for rollout to finish: 1 out of 2 new replicas have been updated
podinfo-primary.test not ready: waiting for rollout to finish: 1 old replicas are pending termination
Routing all traffic to primary
Promotion completed! Scaling down podinfo.test
```

### 8.7 Canary events

```bash
kubectl describe canary podinfo -n test
```

```
Normal   Synced  Initialization done! podinfo.test
Normal   Synced  New revision detected! Scaling up podinfo.test
Normal   Synced  Starting canary analysis for podinfo.test
Normal   Synced  Advance podinfo.test canary weight 10 ... 40
Normal   Synced  Confirm-promotion check acceptance-test passed
Normal   Synced  Copying podinfo.test template spec to podinfo-primary.test
Warning  Synced  podinfo-primary.test not ready: waiting for rollout to finish ...
Normal   Synced  Routing all traffic to primary
Normal   Synced  Promotion completed! Scaling down podinfo.test
```

`Warning` events during promotion are expected while the primary rolls out.

### 8.8 Visualising in Grafana

Run the MetricTemplate query in Grafana to see traffic split and success rate over the canary run.

---

## 9. Rollback Behaviour

If during analysis the failed-check count exceeds `threshold` (e.g. success rate below `min`, or duration above `max`):

1. Flagger stops advancing the weight.
2. All traffic is routed back to `podinfo-primary`.
3. The canary Deployment is scaled to zero.
4. The canary status becomes `Failed`.

Primary was never modified, so users stay on the stable version throughout.

---

## 10. Safe Rollback / Rollout with Stored Manifests (`k8smad`)

When the `k8smad` flag is set to `true` in the Jenkinsfile:

- **Secure manifest storage:** after a successful deployment, key manifest details are stored in Google Cloud Storage (GCS).
- **Rollback:** revert to a previous stable version using the stored manifests.
- **Rollout:** progressively release changes to a wider audience in a controlled way.
- Both can be marked via the **MarkAsDefault** pipeline job.
- **Validation-driven:** only verified versions reach production.

---

## 11. Useful Commands

| Command | Description |
|---|---|
| `kubectl get canary -n <namespace>` | List canary objects |
| `kubectl describe canary <name> -n <namespace>` | Describe canary and show events |
| `kubectl get events -n <namespace>` | List all events |
| `kubectl get pod -n <namespace>` | List pods |
| `kubectl logs <podName> -n <namespace>` | Pod logs |
| `kubectl exec -it <podName> sh -n <namespace>` | Shell into a pod |
| `kubectl get deploy,svc,endpoints -n <namespace> -o wide` | Verify images, selectors, endpoints |

---

## 12. Summary

- `podinfo-primary` serves live traffic; `podinfo` (canary) is scaled up only when a new revision appears.
- Flagger shifts traffic gradually (`stepWeight` up to `maxWeight`) while checking metrics each `interval`.
- Metrics come from MetricTemplates (Prometheus/Grafana); breaching `threshold` triggers automatic rollback.
- After a successful analysis and confirm-promotion approval, the canary spec is copied to primary, traffic returns to primary, and the canary scales to zero.
- Session affinity can pin users to the new version once exposed, avoiding flip-flopping between versions.
