// Infrastructure for the OPTIONAL Microsoft Foundry layer of the Customer reconciliation PoV.
// Provisioned with the Azure Developer CLI:  azd up   (see azure.yaml)
// or without azd:                             scripts/deploy_azure.sh <subscription-id> <env-name> [region]
//
// Creates, in a new resource group rg-<environmentName>:
//   - Log Analytics workspace + Application Insights (tracing for summary, triage and agent runs)
//   - Microsoft Foundry resource (AIServices, keyless: Entra ID only) + Foundry project
//   - Model deployments: model router (default), a standard chat model (fallback), optional extra model
//   - Role assignment: Foundry User (formerly "Azure AI User") for the person running azd
//
// The reconciliation engine (src/lbrecon) runs locally and needs none of this.
// Verify model names, versions and quota in your region before provisioning (Foundry portal > Model catalog).

targetScope = 'subscription'

@minLength(1)
@maxLength(64)
@description('azd environment name; used for the resource group name and the azd-env-name tag.')
param environmentName string

@minLength(1)
@description('Region for all resources. eastus2 and swedencentral offer the model router.')
param location string

@description('Object id of the person (or service principal) that runs the scripts. azd fills this in.')
param principalId string = ''

@allowed([ 'User', 'ServicePrincipal' ])
param principalType string = 'User'

@description('Deploy the model router (recommended default for summaries).')
param deployModelRouter bool = true
param modelRouterVersion string = '2025-11-18'
param modelRouterCapacity int = 50

@description('Deploy a standard chat model as well (used when the router is not available in the region).')
param deployChatModel bool = true
param chatModelName string = 'gpt-4.1-mini'
param chatModelVersion string = '2025-04-14'
param chatModelCapacity int = 50

@description('Optional extra deployment for triage, e.g. Microsoft-Decision-1.1. Empty = skip.')
param extraModelName string = ''
param extraModelFormat string = 'Microsoft'
param extraModelVersion string = '1'
param extraModelCapacity int = 50

@description('Create a Foundry connection to Application Insights for portal tracing (verify API in your tenant).')
param connectAppInsights bool = false

var tags = {
  'azd-env-name': environmentName
  project: 'asset-reconciliation-pov'
  dataClass: 'aggregates-only-by-default'
}
var resourceToken = toLower(uniqueString(subscription().id, environmentName, location))

resource rg 'Microsoft.Resources/resourceGroups@2024-03-01' = {
  name: 'rg-${environmentName}'
  location: location
  tags: tags
}

module monitoring 'modules/monitoring.bicep' = {
  name: 'monitoring'
  scope: rg
  params: {
    location: location
    tags: tags
    logAnalyticsName: 'log-${resourceToken}'
    appInsightsName: 'appi-${resourceToken}'
  }
}

module foundry 'modules/foundry.bicep' = {
  name: 'foundry'
  scope: rg
  params: {
    location: location
    tags: tags
    accountName: 'aif-${resourceToken}'
    projectName: 'proj-lbrecon'
    deployModelRouter: deployModelRouter
    modelRouterVersion: modelRouterVersion
    modelRouterCapacity: modelRouterCapacity
    deployChatModel: deployChatModel
    chatModelName: chatModelName
    chatModelVersion: chatModelVersion
    chatModelCapacity: chatModelCapacity
    extraModelName: extraModelName
    extraModelFormat: extraModelFormat
    extraModelVersion: extraModelVersion
    extraModelCapacity: extraModelCapacity
    connectAppInsights: connectAppInsights
    appInsightsId: monitoring.outputs.appInsightsId
    appInsightsConnectionString: monitoring.outputs.appInsightsConnectionString
  }
}

module roles 'modules/roles.bicep' = if (!empty(principalId)) {
  name: 'roles'
  scope: rg
  params: {
    accountName: foundry.outputs.accountName
    principalId: principalId
    principalType: principalType
  }
}

// Outputs become azd environment values; the postprovision hook writes private .env.azure.
output AZURE_LOCATION string = location
output AZURE_TENANT_ID string = tenant().tenantId
output AZURE_RESOURCE_GROUP string = rg.name
output AZURE_AI_FOUNDRY_NAME string = foundry.outputs.accountName
output AZURE_AI_PROJECT_NAME string = foundry.outputs.projectName
output AZURE_AI_PROJECT_ENDPOINT string = foundry.outputs.projectEndpoint
output AZURE_AI_MODEL_DEPLOYMENT string = foundry.outputs.defaultDeployment
output TRIAGE_MODEL_DEPLOYMENT string = foundry.outputs.triageDeployment
output APPLICATIONINSIGHTS_CONNECTION_STRING string = monitoring.outputs.appInsightsConnectionString
