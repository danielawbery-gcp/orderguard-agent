resource "google_logging_metric" "prompt_injection_blocks" {
  name        = "${replace(var.service_name, "-", "_")}_prompt_injection_blocks"
  description = "Counts requests blocked by the AgentOpsPolicyPlugin prompt-injection guardrail."
  filter      = <<-EOT
    resource.type="cloud_run_revision"
    resource.labels.service_name="${var.service_name}"
    jsonPayload.event="guardrail_blocked_prompt_injection"
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }

  depends_on = [google_project_service.required]
}

resource "google_logging_metric" "hitl_confirmations_requested" {
  name        = "${replace(var.service_name, "-", "_")}_hitl_confirmations_requested"
  description = "Counts high-stakes actions paused for Human-in-the-Loop operator confirmation."
  filter      = <<-EOT
    resource.type="cloud_run_revision"
    resource.labels.service_name="${var.service_name}"
    jsonPayload.event="tool_execution_outcome"
    jsonPayload.human_confirmation_required=true
  EOT

  metric_descriptor {
    metric_kind = "DELTA"
    value_type  = "INT64"
    unit        = "1"
  }

  depends_on = [google_project_service.required]
}
