# Kaspr Kubernetes Operator - Technical Overview

## Core Purpose
Kaspr is a Kubernetes operator that manages stream processing applications built on the [Kaspr framework](https://github.com/TotalWineLabs/kaspr). It simplifies deployment and management of distributed, stateful stream processing pipelines on Kubernetes using Kafka as the messaging backbone.

---

## Architecture & Components

### 1. Main Custom Resource Definitions (CRDs)

#### **KasprApp** - The core application resource
- Represents a distributed stream processing application cluster
- Manages a StatefulSet of Kaspr pods with Kafka connectivity
- Handles: replicas, authentication, storage (persistent/ephemeral), resource limits, Kafka bootstrap servers
- Status tracking: member health, rebalancing state, rollout progress, linked resources
- Features: automatic rebalancing, hung member detection, HPA scaling policies, opt-in vertical
  pod autoscaling (`spec.verticalPodAutoscaler`)
- Scale subresource (`spec.replicas`, `status.replicas`, `status.selector`): `kubectl scale` and
  autoscalers can target a KasprApp

#### **KasprAgent** - Stream processor with transformation pipelines
- Subscribes to Kafka topics/channels as input
- Executes Python code pipelines with operations: `map`, `filter`, table lookups
- Publishes processed data to output topics/channels
- Supports complex processing: initialization code, table joins, conditional routing
- Can partition isolation for parallel processing

#### **KasprTable** - Distributed state table backed by Kafka changelog topics
- Key-value storage with changelog topic persistence
- Supports global (replicated to all nodes) or partitioned tables
- Window operations: tumbling/hopping windows for time-based aggregations
- Serialization: raw, json for keys/values
- Used by agents/webviews for state lookups and joins

#### **KasprWebView** - HTTP endpoint handlers
- Exposes REST APIs (`GET`, `POST`, `PUT`, `DELETE`, etc.)
- Request processing pipelines similar to agents
- Response transformation: status codes, headers, body selectors
- Can interact with tables and send messages to topics
- Supports error handling with custom transformations

#### **KasprTask** - Scheduled/periodic jobs
- Cron-based or interval-based execution
- Runs on leader member only (optional) or all members
- Same processor pipeline model as agents
- Can write to topics and access tables

---

### 2. Operator Architecture Patterns

#### **Handler-Resource Split**
- **Handlers** (`kaspr/handlers/`): Kopf event handlers for CRD lifecycle (create, update, delete, field watches, raw events, and one timer per KasprApp)
- **Resources** (`kaspr/resources/`): Kubernetes resource generation (StatefulSet, Service, ConfigMap, HPA, PVC,
  and the opt-in VerticalPodAutoscaler)
- **Base classes**: All resources inherit from `BaseResource` with common K8s operations

#### **Type System**
- **Models** (`kaspr/types/models/`): Python dataclasses for internal representation
- **Schemas** (`kaspr/types/schemas/`): Marshmallow validation for CRD specs
- Split allows clean validation → internal model conversion

#### **Async Reconciliation Queue**
- Per-app queues, keyed by `(namespace, name)`, prevent duplicate concurrent reconciliations
- `request_reconciliation(name, namespace)` enqueues work
- `names_in_queue` set prevents duplicates; a burst of requests is reconciled once
  (a request waits until requests stop arriving for 1s, at most 10s)
- The KasprApp timer (1.5s tick) processes the queue; a tick with nothing due makes no API calls

---

### 3. Key Operator Features

#### **Subscription-Aware Auto-Rebalancing**
- With static group membership a restarted member gets its old partitions back, so a rollout that changes what an app consumes needs a rebalance (see `docs/user-guide/rebalancing.md`)
- Tracks linked resources (agents, tables) in `status.linkedResources`
- Detects subscription-affecting changes (topic names, patterns, table changelog topics), and records the topics a change removes in `status.rebalance`
- Sets `status.rebalanceRequired` when subscriptions change; it stays set until the rebalance has taken effect
- Once the rollout of the new subscriptions has finished and every member is ready, asks every member to rejoin its group (the broker's group leader is always among them), unless their assignments already match the change
- Checks the assignments members report: every topic the app consumes by name must be assigned, and no removed topic still assigned; requests again if not, then gives up and reports the unassigned topics (`RebalanceNotEffective` event)
- Refreshes the app's status every `REBALANCE_CHECK_INTERVAL_SECONDS` while a rebalance is pending
- Members still rebalancing past the group's session timeout after a requested rebalance are restarted as hung
- Configurable via `kaspr.io/auto-rebalance` annotation or global config

#### **Vertical Pod Autoscaling (opt-in)**
- `spec.verticalPodAutoscaler.enabled: true` makes the operator manage a VerticalPodAutoscaler
  `<app>-app-vpa`, owned by the app; nothing is created otherwise (see
  `docs/user-guide/vertical-pod-autoscaling.md`)
- Controls only the kaspr container: by default its CPU requests (`RequestsOnly`, so the limits
  in `spec.resources` stay ceilings), applied in place (`InPlaceOrRecreate`)
- The VPA is an add-on: its API is discovered once a minute (shared by all apps), never assumed.
  Without it, without RBAC for it, or when it rejects the object, the app is reconciled as usual
  and the `VerticalPodAutoscalerReady` condition (plus an event on change) says why
- Targets the KasprApp through its scale subresource, or the StatefulSet while the cluster's CRD
  predates it; synchronized after all other resources
- With `memory` controlled, the kaspr container restarts on memory resizes (`resizePolicy`), since
  Kaspr sizes its RocksDB block cache from the memory limit at startup

#### **Hung Member Detection & Recovery**
- Monitors members stuck in rebalancing state (3-strike system)
- Tracks `lastTransitionTime` for member state changes
- Configurable threshold (default 300s) via annotation or global config
- Terminates hung pods after 3 consecutive detections
- Limits to 5 concurrent terminations to avoid cluster instability
- Only runs when rollout complete (`Progressing=False`)

#### **Instrumentation & Observability**
- **Sensor pattern** (Faust-inspired): lifecycle hooks for monitoring
- **PrometheusMonitor**: Exposes operator metrics via `/metrics`
  - Reconciliation loop metrics: duration, queue depth, errors
  - Rebalance & member health: rebalance duration, hung members, state transitions
  - Resource sync metrics: K8s operation latency, drift detection
- **SensorDelegate**: Multiplexes events to multiple sensors

#### **Resource Ownership & Label Selectors**
- Child resources (agents, tables, etc.) linked via `kaspr.io/app: <app-name>` label
- Operator lists child resources by label selector when reconciling an app
- Raw-event handlers on child resources request reconciliation of the parent app when a
  child is added, deleted, moved to another app, or its spec or labels change
- An app tells its children when it is created or deleted (`status.app.status`), so children
  do not poll for their app

#### **Volume-Mounted Resource Patterns**
- Agent/table/webview Python code stored in ConfigMaps
- Mounted into KasprApp pods as volumes
- Allows hot-reloading of processing logic without image rebuilds

---

### 4. Configuration & Settings

#### **Environment-Driven Configuration** (`kaspr/types/settings.py`)
- `INITIAL_MAX_REPLICAS`: Starting replica limit for scale-up
- `HPA_SCALE_UP_POLICY_*`: Horizontal pod autoscaler policies
- `CLIENT_STATUS_CHECK_ENABLED`: Web client health checking
- `AUTO_REBALANCE_ENABLED`: Global auto-rebalance toggle
- `REBALANCE_CHECK_INTERVAL_SECONDS`: Status refresh interval while a rebalance is pending (5s)
- `REBALANCE_VERIFY_DELAY_SECONDS`: Time a requested rebalance is given before assignments are checked (15s)
- `REBALANCE_MAX_ATTEMPTS`: Requests per subscription change while the assignment does not match it (3)
- `REBALANCE_VERIFY_TIMEOUT_SECONDS`: Time after the first request after which the operator gives up (600s)
- `HUNG_MEMBER_DETECTION_ENABLED`: Global hung detection toggle
- `HUNG_REBALANCING_THRESHOLD_SECONDS`: Default hung threshold (300s)
- `STATUS_UPDATE_INTERVAL_SECONDS`: Interval between app status refreshes (30s)
- `RECONCILE_INTERVAL_SECONDS`: Interval between periodic full reconciliations that repair drift
  producing no event, e.g. a deleted Service or component ConfigMap (300s; 0 disables)

#### **Per-App Annotation Overrides**
- `kaspr.io/pause-reconciliation`: Pause reconciliation loop
- `kaspr.io/rebalance`: Manual rebalance trigger
- `kaspr.io/auto-rebalance`: Override global auto-rebalance
- `kaspr.io/hung-member-detection-enabled`: Override global hung detection
- `kaspr.io/hung-rebalancing-threshold-seconds`: Override hung threshold

---

### 5. Reconciliation Lifecycle

Reconciliation is event-driven. All work for one app runs in its timer, one piece at a time:

1. **Trigger**: a change to the app (create/resume/update handlers) or to one of its child
   resources (raw-event handlers) enqueues a reconciliation. Reconciliations also run as a
   retry 30s after a failure, as a periodic drift check (`RECONCILE_INTERVAL_SECONDS`), and
   when a status refresh finds the StatefulSet missing or changed.
2. **Queue**: Request enqueued if not already queued
3. **Dequeue**: The app's timer picks up work
4. **Reconcile**: 
   - List the app's child resources (one request per kind)
   - Sync their ConfigMaps (one list request; patch only what differs), before the
     StatefulSet whose pods mount them
   - Synchronize desired state (StatefulSet, Service, ConfigMap, etc.); the StatefulSet's
     `kaspr.io/resource-hash` annotation makes any change to its rendering visible as drift
   - Synchronize the opt-in VerticalPodAutoscaler last, recording its outcome for the status
   - Patch resources if needed
5. **Status Update** (after each reconciliation, and every `STATUS_UPDATE_INTERVAL_SECONDS`): 
   - Read the StatefulSet and fetch member status from the app's web API
   - List pods only if the StatefulSet changed since the last refresh
   - Detect subscription changes (after reconciliations, from the listed child resources)
   - Detect hung members
   - Report `status.replicas` and `status.selector` (read by the scale subresource)
   - Update conditions (`Progressing`, `Ready`, and `VerticalPodAutoscalerReady` while enabled)
   - Attempt auto-rebalance if required, or check that a requested one took effect
   - Patch only the status fields that changed
6. **Cleanup**: Mark work done, allow re-queuing

---

### 6. Web Client Integration

- KasprApp pods expose HTTP API for cluster operations
- Operator uses `kaspr/web/client.py` to interact:
  - `GET /status/`: Fetch member health, rebalancing state, version
  - `POST /signal/rebalance/`: Ask a member to rejoin its consumer group (sent to every member)
- Status checks configurable via `CLIENT_STATUS_CHECK_ENABLED`
- Timeout configurable via `CLIENT_STATUS_CHECK_TIMEOUT_SECONDS`

---

## Development Context

### **Technology Stack**
- Python 3.x with async/await
- [Kopf](https://kopf.readthedocs.io/) - Kubernetes operator framework
- kubernetes_asyncio - Async Kubernetes client
- Marshmallow - Schema validation
- Prometheus - Metrics exposition
- Kafka - Messaging backbone (via Kaspr framework)

### **Key Files for New CRD Development**
1. `helm/charts/operator/crds/<resource>.crd.yaml` - CRD definition
2. `kaspr/types/models/<resource>_spec.py` - Internal model
3. `kaspr/types/schemas/<resource>_spec.py` - Validation schema
4. `kaspr/handlers/<resource>.py` - Kopf event handlers
5. `kaspr/resources/<resource>.py` - K8s resource generation
6. `kaspr/app.py` - Register handlers on startup

### **Code Organization**
```
kaspr-operator/
├── helm/charts/operator/           # Helm chart: the operator's Deployment and RBAC
│   └── crds/                       # CRD YAML definitions
├── kaspr/
│   ├── app.py                      # Main entry point, Kopf startup
│   ├── handlers/                   # Kopf event handlers
│   │   ├── kasprapp.py            # Core reconciliation logic
│   │   ├── kaspragent.py
│   │   ├── kasprtable.py
│   │   ├── kasprwebview.py
│   │   └── kasprtask.py
│   ├── resources/                  # K8s resource generation
│   │   ├── base.py                # BaseResource with common operations
│   │   ├── kasprapp.py
│   │   ├── kaspragent.py
│   │   └── ...
│   ├── types/
│   │   ├── settings.py            # Environment config
│   │   ├── models/                # Python dataclasses
│   │   └── schemas/               # Marshmallow validation
│   ├── utils/
│   │   ├── helpers.py             # upsert_condition, etc.
│   │   └── errors.py
│   ├── web/                        # Web client for Kaspr pods
│   │   ├── client.py
│   │   └── session.py
│   └── sensors/                    # Monitoring infrastructure
│       ├── base.py                # OperatorSensor base class
│       ├── prometheus.py          # PrometheusMonitor
│       └── delegate.py            # SensorDelegate multiplexer
└── examples/                       # Example CRD manifests
```

---

## Common Patterns & Best Practices

### **Adding a New CRD**
1. Define CRD YAML in `helm/charts/operator/crds/` with `x-kubernetes-preserve-unknown-fields: true` for flexible schemas
2. Create model in `kaspr/types/models/<resource>_spec.py`
3. Create schema in `kaspr/types/schemas/<resource>_spec.py`
4. Implement handler in `kaspr/handlers/<resource>.py` with Kopf decorators
5. Implement resource class in `kaspr/resources/<resource>.py` inheriting from `BaseResource`
6. Register handlers in `kaspr/app.py` imports
7. Add sensor hooks if monitoring is needed

### **Status Condition Management**
Use `upsert_condition()` from `kaspr/utils/helpers.py` for consistent status updates:
```python
conds = upsert_condition(conds, {
    "type": "Progressing", 
    "status": "True",
    "reason": "Reconciling",
    "message": "Waiting for resources",
    "observedGeneration": gen
})
```

### **Resource Generation Pattern**
1. Spec validation via Marshmallow schemas
2. Kubernetes manifest generation in `render_*()` methods
3. Apply/patch through `kubernetes_asyncio` client with error handling
4. Hash annotations for change detection: `kaspr.io/resource-hash`

### **Instrumentation**
Always instrument critical operations:
```python
sensor = get_sensor()
if sensor:
    state = sensor.on_operation_start(...)
    # ... do work ...
    sensor.on_operation_complete(..., state, success)
```

---

## Current Development

### **Active Branch: hung-detection**
Features implemented:
- Hung member detection (3-strike system)
- Member state tracking with `lastTransitionTime`
- Automatic pod termination for hung members
- Prometheus metrics for hung member monitoring
- Configurable thresholds per-app or globally

### **Recent Enhancements**
- Subscription-aware auto-rebalancing
- Enhanced status tracking for linked resources
- Prometheus metrics for all operator lifecycle events
- Queue-based reconciliation to prevent duplicate work
- Resource drift detection capabilities

---

## Operational Notes

### **Annotation-Driven Operations**
Certain operations can be triggered via annotations on KasprApp resources:
- `kaspr.io/pause-reconciliation: "true"` - Pause reconciliation loop
- `kaspr.io/rebalance: "true"` - Trigger ad-hoc cluster rebalance (auto-removed after attempt)

### **Gotchas**
- Always set `PYTHONPATH` when running locally: `export PYTHONPATH="${PYTHONPATH}:$(pwd)"`
- Child resources require proper labels for ownership (`kaspr.io/app: <app-name>`)
- StatefulSet updates require careful deletion timeout handling (see `STATEFULSET_DELETION_TIMEOUT_SECONDS`)
- Web client operations are async and require proper session management
- The operator expects child resources to have proper labels for ownership

### **Local Development**
```bash
# Install dependencies
pip install -r requirements-dev.txt

# Run operator locally (watches all namespaces)
kopf run kaspr/app.py --verbose --all-namespaces

# Apply test resources
kubectl apply -f examples/app/basic.yaml
kubectl apply -f examples/agent/basic.yaml
```

---

## Related Documentation
- [Kaspr Framework](https://github.com/TotalWineLabs/kaspr)
- [Kopf Documentation](https://kopf.readthedocs.io/)
- See `README.md` for installation and usage
- See `RUNNING.md` for operational guide
- See `.github/copilot-instructions.md` for AI assistant context
