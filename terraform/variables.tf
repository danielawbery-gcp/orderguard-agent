variable "project_id" {
  description = "Synthetic GCP project ID hosting the OrderGuard Agent."
  type        = string
}

variable "region" {
  description = "Google Cloud region for Cloud Run, Artifact Registry, and Vertex AI."
  type        = string
  default     = "us-central1"
}

variable "service_name" {
  description = "Cloud Run service name for the OrderGuard ADK service."
  type        = string
  default     = "orderguard-agent"
}

variable "container_image" {
  description = "Container image URI built from the root Dockerfile."
  type        = string
  default     = "us-central1-docker.pkg.dev/synthetic-orderguard-demo/orderguard-repo/orderguard-agent:latest"
}

variable "fast_model" {
  description = "Low-latency Gemini model for intake, tool lookups, and self-eval critic."
  type        = string
  default     = "gemini-2.5-flash"
}

variable "reasoning_model" {
  description = "High-reasoning Gemini model reserved for complex resolution planning."
  type        = string
  default     = "gemini-2.5-pro"
}

variable "gemini_api_key_secret_id" {
  description = "Secret Manager secret ID holding the Gemini API key (optional when using Vertex AI)."
  type        = string
  default     = "orderguard-gemini-api-key"
}

variable "hitl_refund_threshold_usd" {
  description = "Refund threshold in USD above which Human-in-the-Loop approval is mandatory."
  type        = number
  default     = 50
}

variable "enable_cloud_dlp" {
  description = "Enable Google Cloud DLP active PII de-identification."
  type        = bool
  default     = true
}

variable "enable_cloud_trace" {
  description = "Enable OpenTelemetry span export to Google Cloud Trace."
  type        = bool
  default     = true
}
