output "cloud_run_service_url" {
  description = "HTTPS endpoint of the deployed OrderGuard Cloud Run service."
  value       = google_cloud_run_v2_service.orderguard.uri
}

output "runtime_service_account_email" {
  description = "Least-privilege runtime service account attached to the agent."
  value       = google_service_account.agent_runtime.email
}

output "artifact_registry_repository" {
  description = "Artifact Registry Docker repository storing agent container images."
  value       = google_artifact_registry_repository.orderguard.id
}

output "gemini_secret_resource_id" {
  description = "Google Cloud Secret Manager secret resource ID for API key injection."
  value       = google_secret_manager_secret.gemini_api_key.id
}
