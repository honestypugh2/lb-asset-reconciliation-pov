// Microsoft Foundry resource (AIServices) + project + model deployments. Keyless: local auth disabled.
param location string
param tags object
param accountName string
param projectName string

param deployModelRouter bool
param modelRouterVersion string
param modelRouterCapacity int
param deployChatModel bool
param chatModelName string
param chatModelVersion string
param chatModelCapacity int
param extraModelName string
param extraModelFormat string
param extraModelVersion string
param extraModelCapacity int

param connectAppInsights bool
param appInsightsId string
@secure()
param appInsightsConnectionString string

resource account 'Microsoft.CognitiveServices/accounts@2026-11-01' = {
  name: accountName
  location: location
  kind: 'AIServices'
  sku: { name: 'S0' }
  identity: { type: 'SystemAssigned' }
  tags: tags
  properties: {
    customSubDomainName: accountName
    allowProjectManagement: true
    disableLocalAuth: true
    publicNetworkAccess: 'Enabled'
  }
}

resource project 'Microsoft.CognitiveServices/accounts/projects@2026-11-01' = {
  parent: account
  name: projectName
  location: location
  identity: { type: 'SystemAssigned' }
  tags: tags
  properties: {
    displayName: 'Customer asset reconciliation PoV'
    description: 'Summary, triage and evaluation for one-time hardware asset validation.'
  }
}

// Account child operations share a control-plane lock; serialize projects and deployments.
resource router 'Microsoft.CognitiveServices/accounts/deployments@2026-11-01' = if (deployModelRouter) {
  parent: account
  name: 'model-router'
  sku: { name: 'GlobalStandard', capacity: modelRouterCapacity }
  properties: {
    model: { format: 'OpenAI', name: 'model-router', version: modelRouterVersion }
  }
  dependsOn: [ project ]
}

resource chat 'Microsoft.CognitiveServices/accounts/deployments@2026-11-01' = if (deployChatModel) {
  parent: account
  name: chatModelName
  sku: { name: 'GlobalStandard', capacity: chatModelCapacity }
  properties: {
    model: { format: 'OpenAI', name: chatModelName, version: chatModelVersion }
  }
  dependsOn: [ project, router ]
}

var extraDeploymentName = empty(extraModelName) ? 'unused' : toLower(replace(extraModelName, '.', '-'))

resource extra 'Microsoft.CognitiveServices/accounts/deployments@2026-11-01' = if (!empty(extraModelName)) {
  parent: account
  name: extraDeploymentName
  sku: { name: 'GlobalStandard', capacity: extraModelCapacity }
  properties: {
    model: { format: extraModelFormat, name: extraModelName, version: extraModelVersion }
  }
  dependsOn: [ project, router, chat ]
}

resource appInsightsConnection 'Microsoft.CognitiveServices/accounts/connections@2026-11-01' = if (connectAppInsights) {
  parent: account
  name: 'appinsights'
  properties: {
    category: 'AppInsights'
    target: appInsightsId
    authType: 'ApiKey'
    isSharedToAll: true
    credentials: { key: appInsightsConnectionString }
    metadata: { ApiType: 'Azure', ResourceId: appInsightsId }
  }
  dependsOn: [ project, router, chat, extra ]
}

var defaultDeployment = deployModelRouter ? 'model-router' : (deployChatModel ? chatModelName : '')

output accountName string = account.name
output projectName string = project.name
output projectEndpoint string = 'https://${accountName}.services.ai.azure.com/api/projects/${projectName}'
output defaultDeployment string = defaultDeployment
output triageDeployment string = empty(extraModelName) ? defaultDeployment : extraDeploymentName
