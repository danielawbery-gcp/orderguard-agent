locals {
  runtime_roles = toset([
    "roles/aiplatform.user",
    "roles/cloudtrace.agent",
    "roles/dlp.user",
    "roles/logging.logWriter",
    "roles/monitoring.metricWriter",
  ])
}

resource "google_service_account" "agent_runtime" {
  account_id   = "${var.service_name}-sa"
  display_name = "OrderGuard Agent Least-Privilege Runtime SA"
  description  = "Dedicated identity for OrderGuard Cloud Run and Vertex AI Agent Engine."

  depends_on = [google_project_service.required]
}

resource "google_project_iam_member" "agent_runtime_roles" {
  for_each = local.runtime_roles
  project  = var.project_id
  role     = each.value
  member   = "serviceAccount:${google_service_account.agent_runtime.email}"
}
