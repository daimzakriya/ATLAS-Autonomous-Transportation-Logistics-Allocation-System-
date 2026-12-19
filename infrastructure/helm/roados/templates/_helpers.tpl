{{- define "roados.labels" -}}
app.kubernetes.io/part-of: roados
app.kubernetes.io/managed-by: {{ .Release.Service }}
helm.sh/chart: {{ .Chart.Name }}-{{ .Chart.Version }}
{{- end }}
{{- define "roados.secretName" -}}
{{- if .Values.secrets.existingSecret }}{{ .Values.secrets.existingSecret }}{{ else }}{{ .Release.Name }}-secrets{{ end -}}
{{- end }}
{{- define "roados.backendImage" -}}
{{ .Values.image.backend.repository }}:{{ .Values.image.backend.tag }}
{{- end }}
{{- define "roados.env" -}}
- { name: ROADOS_ENV, value: {{ .Values.env | quote }} }
- { name: EVENT_BUS, value: {{ .Values.eventBus | quote }} }
{{- if .Values.kafka.fromSecret }}
- name: KAFKA_BOOTSTRAP_SERVERS
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_BOOTSTRAP_SERVERS } }
- name: KAFKA_SASL_USERNAME
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_SASL_USERNAME } }
- name: KAFKA_SASL_PASSWORD
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: KAFKA_SASL_PASSWORD } }
{{- else }}
- { name: KAFKA_BOOTSTRAP_SERVERS, value: {{ .Values.kafka.bootstrap | quote }} }
{{- end }}
- { name: KAFKA_SECURITY_PROTOCOL, value: {{ .Values.kafka.securityProtocol | quote }} }
- { name: KAFKA_REPLICATION_FACTOR, value: {{ .Values.kafka.replicationFactor | quote }} }
- { name: TRUSTED_PROXY_HOPS, value: {{ .Values.trustedProxyHops | quote }} }
- { name: PUBLIC_WEB_URL, value: {{ .Values.publicWebUrl | quote }} }
- { name: S3_ENDPOINT_URL, value: {{ .Values.s3.endpointUrl | quote }} }
- { name: S3_BUCKET, value: {{ .Values.s3.bucket | quote }} }
- { name: S3_REGION, value: {{ .Values.s3.region | quote }} }
- { name: SMTP_HOST, value: {{ .Values.smtp.host | quote }} }
- { name: SMTP_PORT, value: {{ .Values.smtp.port | quote }} }
- { name: OSRM_URL, value: {{ include "roados.osrmUrl" . | quote }} }
- { name: OTEL_EXPORTER_OTLP_ENDPOINT, value: {{ .Values.otlpEndpoint | quote }} }
- { name: CORS_ORIGINS, value: {{ printf "[\"%s\"]" .Values.publicWebUrl | quote }} }
- name: DATABASE_URL
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: DATABASE_URL } }
- name: REDIS_URL
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: REDIS_URL } }
- name: JWT_SECRET
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: JWT_SECRET } }
{{- if .Values.s3.endpointUrl }}
- name: S3_ACCESS_KEY
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: S3_ACCESS_KEY } }
- name: S3_SECRET_KEY
  valueFrom: { secretKeyRef: { name: {{ include "roados.secretName" . }}, key: S3_SECRET_KEY } }
{{- else }}
- { name: S3_ACCESS_KEY, value: "" }
- { name: S3_SECRET_KEY, value: "" }
{{- end }}
{{- end }}
{{- define "roados.podSecurity" -}}
securityContext:
  runAsNonRoot: true
  runAsUser: 10001
  seccompProfile: { type: RuntimeDefault }
{{- end }}
{{- define "roados.containerSecurity" -}}
securityContext:
  allowPrivilegeEscalation: false
  readOnlyRootFilesystem: true
  capabilities: { drop: ["ALL"] }
{{- end }}
{{- /* Routing engine address: an explicit osrmUrl wins; otherwise the in-chart OSRM when enabled; empty = corridor graph. */ -}}
{{- define "roados.osrmUrl" -}}
{{- if .Values.osrmUrl }}{{ .Values.osrmUrl }}{{ else if .Values.osrm.enabled }}http://roados-osrm:5000{{ end -}}
{{- end }}
{{- /* DB pool env for one component: (include "roados.dbPool" .Values.api.db) */ -}}
{{- define "roados.dbPool" -}}
- { name: DB_POOL_SIZE, value: {{ .poolSize | quote }} }
- { name: DB_MAX_OVERFLOW, value: {{ .maxOverflow | quote }} }
{{- end }}
{{- define "roados.maxPods" -}}
{{- if .hpa.enabled }}{{ .hpa.max }}{{ else }}{{ .replicas }}{{ end -}}
{{- end }}
{{- /* Worst-case connections the backend can open; fails the render when it exceeds db.connectionLimit. */ -}}
{{- define "roados.dbBudget" -}}
{{- $v := .Values }}
{{- $api := mul (include "roados.maxPods" $v.api | int) (int $v.api.workers) (add $v.api.db.poolSize $v.api.db.maxOverflow) }}
{{- $tp := ternary (int $v.tracking.workers) (add (int $v.tracking.workers) 1) $v.tracking.separateConsumer }}
{{- $trk := mul (include "roados.maxPods" $v.tracking | int) $tp (add $v.tracking.db.poolSize $v.tracking.db.maxOverflow) }}
{{- $con := ternary (mul (int $v.tracking.consumer.replicas) (add $v.tracking.consumer.db.poolSize $v.tracking.consumer.db.maxOverflow)) 0 $v.tracking.separateConsumer }}
{{- $wrk := mul (int $v.worker.replicas) (add $v.worker.db.poolSize $v.worker.db.maxOverflow) }}
{{- $total := add $api $trk $con $wrk }}
{{- if and (gt (int $v.db.connectionLimit) 0) (gt (int $total) (int $v.db.connectionLimit)) }}
{{- fail (printf "database connection budget exceeded: worst case %d connections (api %d, tracking %d, consumer %d, worker %d) > db.connectionLimit %d - lower pool sizes or HPA maxima, or use a larger database" (int $total) (int $api) (int $trk) (int $con) (int $wrk) (int $v.db.connectionLimit)) }}
{{- end }}
{{- $total -}}
{{- end }}
