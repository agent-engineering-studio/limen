// Limen su Azure, variante PaaS gestita: Container Apps + PostgreSQL Flexible
// Server (PostGIS) + Azure Files. Vedi README.md accanto per architettura,
// costi e ordine dei passi; gli script in scripts/ chiamano questo file.
//
// Due fasi, lo stesso template (idempotente):
//   deployApps=false  rete, database, storage, ambiente, job `limen-cli`
//                     → qui si ripristina il backup, con API e core assenti
//   deployApps=true   in più proxy, web, api, tile, core, lab-agents (e MCP)
//
// Open-Meteo non c'è: Limen la sta togliendo dalle dipendenze. Fino ad allora
// valgono le OPENMETEO__* che app.env passa (vuote = API pubblica).
//
// Gli invarianti del compose valgono anche qui: il core gira a UNA replica
// (`_sweep_lock` è in-process), lo scheduler è spento nell'API, il database
// non è raggiungibile da Internet (subnet delegata + DNS privato).

targetScope = 'resourceGroup'

@description('Prefisso dei nomi delle risorse (minuscole, 3-12 caratteri).')
@minLength(3)
@maxLength(12)
param nome string = 'limen'

param location string = resourceGroup().location

@description('false = solo infrastruttura e job (fase di ripristino); true = anche le app.')
param deployApps bool = false

@description('Prefisso delle immagini di Limen (le stesse di GHCR del compose).')
param imagePrefix string = 'ghcr.io/agent-engineering-studio/limen-'

@description('Tag delle immagini: lo stesso commit del server di origine (mai latest).')
param imageTag string

param tileservImage string = 'docker.io/pramsey/pg_tileserv:20250131'
param caddyImage string = 'caddy:2.8.4'

@description('SKU del server PostgreSQL (Standard_D4ds_v5 = 4 vCore, 16 GiB).')
param pgSku string = 'Standard_D4ds_v5'
@allowed(['Burstable', 'GeneralPurpose', 'MemoryOptimized'])
param pgTier string = 'GeneralPurpose'
param pgStorageGb int = 256
param pgBackupRetentionDays int = 14
param pgAdminLogin string = 'limen'
@secure()
param pgAdminPassword string
@secure()
param tilesPassword string
@description('Password del ruolo limen_lab_agents (migrazione 125): lo imposta limen-core al boot, lo usa limen-lab-agents.')
@secure()
param labAgentsPassword string

@description('Il server MCP limen-ops (ingress pubblico, admin dietro token).')
param deployMcp bool = false
@secure()
param mcpAdminToken string = ''
@secure()
param installazioneToken string = ''

@description('Variabili in più per api, core, mcp e job, da app.env: JSON [{"name":..,"value":..}]. Vanno tutte come secret.')
@secure()
param extraEnvJson string = ''

@description('Dimensioni (vCPU / GiB) — nel profilo Consumption il rapporto è 1:2.')
param coreCpu string = '4.0'
param coreMemory string = '8Gi'
@description('limen-lab-agents: tutta l\'AI, 1 GiB come LIMEN_LAB_AGENTS_MEMORIA nel compose.')
param labAgentsCpu string = '0.5'
param labAgentsMemory string = '1Gi'
param apiCpu string = '1.0'
param apiMemory string = '2Gi'
param apiMaxReplicas int = 3

param logDailyCapGb string = '1'

@description('La DATA_ROOT del server di origine: la share `dati` si monta allo stesso percorso, così i percorsi assoluti in app.env e nel database restano veri.')
param dataRoot string = '/var/lib/limen/dati'

@description('Quote delle share (GiB). Lo standard si paga sull\'usato, non sulla quota.')
param datiQuotaGb int = 4096
param oggettiQuotaGb int = 1024
param backupQuotaGb int = 256

var tag = { applicazione: 'limen', variante: 'azure-paas' }
var sfx = uniqueString(resourceGroup().id)
var pgName = '${nome}-pg-${sfx}'
var stName = take('${replace(nome, '-', '')}st${sfx}', 24)
var stBackupName = take('${replace(nome, '-', '')}bk${sfx}', 24)
var envName = '${nome}-env'
var extraEnv = json(empty(extraEnvJson) ? '[]' : extraEnvJson)
var pgHost = '${pgName}.postgres.database.azure.com'
var dbUrl = 'postgresql://${pgAdminLogin}:${uriComponent(pgAdminPassword)}@${pgHost}:5432/limen?sslmode=require'
var mlflowUrl = 'postgresql://${pgAdminLogin}:${uriComponent(pgAdminPassword)}@${pgHost}:5432/mlflow?sslmode=require'
var labAgentsUrl = 'postgresql://limen_lab_agents:${uriComponent(labAgentsPassword)}@${pgHost}:5432/limen?sslmode=require'
var tilesUrl = 'postgres://limen_tiles:${uriComponent(tilesPassword)}@${pgHost}:5432/limen?sslmode=require'

// ── Log ──────────────────────────────────────────────────────────────────
resource log 'Microsoft.OperationalInsights/workspaces@2023-09-01' = {
  name: '${nome}-log'
  location: location
  tags: tag
  properties: {
    sku: { name: 'PerGB2018' }
    retentionInDays: 30
    // Un tetto giornaliero: il core logga in JSON ogni job, e senza tetto
    // la voce che cresce da sola sulla bolletta è questa.
    workspaceCapping: { dailyQuotaGb: json(logDailyCapGb) }
  }
}

// ── Rete: il database sta su una subnet delegata, senza IP pubblico ──────
resource vnet 'Microsoft.Network/virtualNetworks@2024-01-01' = {
  name: '${nome}-vnet'
  location: location
  tags: tag
  properties: {
    addressSpace: { addressPrefixes: ['10.40.0.0/16'] }
    subnets: [
      {
        name: 'aca'
        properties: {
          addressPrefix: '10.40.0.0/23'
          delegations: [{ name: 'aca', properties: { serviceName: 'Microsoft.App/environments' } }]
        }
      }
      {
        name: 'pg'
        properties: {
          addressPrefix: '10.40.2.0/24'
          delegations: [
            { name: 'pg', properties: { serviceName: 'Microsoft.DBforPostgreSQL/flexibleServers' } }
          ]
        }
      }
    ]
  }
}

resource dns 'Microsoft.Network/privateDnsZones@2020-06-01' = {
  name: '${pgName}.private.postgres.database.azure.com'
  location: 'global'
  tags: tag
}

resource dnsLink 'Microsoft.Network/privateDnsZones/virtualNetworkLinks@2020-06-01' = {
  parent: dns
  name: '${nome}-vnet'
  location: 'global'
  properties: {
    registrationEnabled: false
    virtualNetwork: { id: vnet.id }
  }
}

// ── PostgreSQL 16 + PostGIS + pgvector + pg_cron ─────────────────────────
resource pg 'Microsoft.DBforPostgreSQL/flexibleServers@2024-08-01' = {
  name: pgName
  location: location
  tags: tag
  sku: { name: pgSku, tier: pgTier }
  properties: {
    version: '16'
    administratorLogin: pgAdminLogin
    administratorLoginPassword: pgAdminPassword
    storage: { storageSizeGB: pgStorageGb, autoGrow: 'Enabled' }
    backup: { backupRetentionDays: pgBackupRetentionDays, geoRedundantBackup: 'Disabled' }
    highAvailability: { mode: 'Disabled' }
    network: {
      delegatedSubnetResourceId: vnet.properties.subnets[1].id
      privateDnsZoneArmResourceId: dns.id
      publicNetworkAccess: 'Disabled'
    }
  }
  dependsOn: [dnsLink]
}

// I parametri del server uno dopo l'altro: due aggiornamenti concorrenti
// della configurazione si rifiutano a vicenda (ServerIsBusy).
resource pgExt 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'azure.extensions'
  properties: { value: 'POSTGIS,VECTOR,PG_CRON,CITEXT', source: 'user-override' }
}

resource pgPreload 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'shared_preload_libraries'
  properties: { value: 'pg_cron,pg_stat_statements', source: 'user-override' }
  dependsOn: [pgExt]
}

resource pgCronDb 'Microsoft.DBforPostgreSQL/flexibleServers/configurations@2024-08-01' = {
  parent: pg
  name: 'cron.database_name'
  properties: { value: 'limen', source: 'user-override' }
  dependsOn: [pgPreload]
}

resource dbLimen 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'limen'
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [pgCronDb]
}

resource dbMlflow 'Microsoft.DBforPostgreSQL/flexibleServers/databases@2024-08-01' = {
  parent: pg
  name: 'mlflow'
  properties: { charset: 'UTF8', collation: 'en_US.utf8' }
  dependsOn: [dbLimen]
}

// ── Azure Files: volumi del compose ──────────────────────────────────────
resource st 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: stName
  location: location
  tags: tag
  sku: { name: 'Standard_LRS' }
  kind: 'StorageV2'
  properties: {
    minimumTlsVersion: 'TLS1_2'
    allowBlobPublicAccess: false
    largeFileSharesState: 'Enabled'
  }
}

resource stFiles 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: st
  name: 'default'
}

// `dati` è la DATA_ROOT di origine copiata intera (03-copia-dati.sh): dataset,
// report, geodati, raster, archivio radar, tile del rilievo, mlruns.
var shares = [
  { name: 'oggetti', quota: oggettiQuotaGb }
  { name: 'dati', quota: datiQuotaGb }
]

resource share 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = [
  for s in shares: {
    parent: stFiles
    name: s.name
    properties: { shareQuota: s.quota, accessTier: 'TransactionOptimized' }
  }
]

// Il backup in un account a parte e geo-ridondante: come BACKUP__* nel
// compose, separato dallo store dell'app, così un errore sull'uno non tocca
// l'altro e un guasto della regione non porta via entrambi.
resource stBackup 'Microsoft.Storage/storageAccounts@2023-05-01' = {
  name: stBackupName
  location: location
  tags: tag
  sku: { name: 'Standard_GRS' }
  kind: 'StorageV2'
  properties: { minimumTlsVersion: 'TLS1_2', allowBlobPublicAccess: false }
}

resource stBackupFiles 'Microsoft.Storage/storageAccounts/fileServices@2023-05-01' = {
  parent: stBackup
  name: 'default'
}

resource shareBackup 'Microsoft.Storage/storageAccounts/fileServices/shares@2023-05-01' = {
  parent: stBackupFiles
  name: 'backup'
  properties: { shareQuota: backupQuotaGb, accessTier: 'Cool' }
}

// ── Ambiente Container Apps ──────────────────────────────────────────────
resource env 'Microsoft.App/managedEnvironments@2024-03-01' = {
  name: envName
  location: location
  tags: tag
  properties: {
    appLogsConfiguration: {
      destination: 'log-analytics'
      logAnalyticsConfiguration: {
        customerId: log.properties.customerId
        sharedKey: log.listKeys().primarySharedKey
      }
    }
    vnetConfiguration: {
      infrastructureSubnetId: vnet.properties.subnets[0].id
      internal: false
    }
    workloadProfiles: [{ name: 'Consumption', workloadProfileType: 'Consumption' }]
  }
}

resource envShare 'Microsoft.App/managedEnvironments/storages@2024-03-01' = [
  for s in shares: {
    parent: env
    name: s.name
    properties: {
      azureFile: {
        accountName: st.name
        accountKey: st.listKeys().keys[0].value
        shareName: s.name
        accessMode: 'ReadWrite'
      }
    }
    dependsOn: [share]
  }
]

resource envShareBackup 'Microsoft.App/managedEnvironments/storages@2024-03-01' = {
  parent: env
  name: 'backup'
  properties: {
    azureFile: {
      accountName: stBackup.name
      accountKey: stBackup.listKeys().keys[0].value
      shareName: 'backup'
      accessMode: 'ReadWrite'
    }
  }
  dependsOn: [shareBackup]
}

// SMB monta tutto come root: 0777 perché l'immagine gira come `limen`.
// nobrl: niente lock di byte-range, che SMB non regge con sqlite e tar.
var smb = 'dir_mode=0777,file_mode=0777,mfsymlinks,nobrl'

var volumes = [
  { name: 'oggetti', storageType: 'AzureFile', storageName: 'oggetti', mountOptions: smb }
  { name: 'dati', storageType: 'AzureFile', storageName: 'dati', mountOptions: smb }
  { name: 'backup', storageType: 'AzureFile', storageName: 'backup', mountOptions: smb }
]

// Gli stessi percorsi del compose, con le stesse sottocartelle di DATA_ROOT
// che il compose usa di default. Le crea 02-infrastruttura.sh: un subPath
// che non esiste ferma il container.
var mounts = [
  { volumeName: 'oggetti', mountPath: '/var/lib/limen/objects' }
  { volumeName: 'dati', mountPath: dataRoot }
  { volumeName: 'dati', mountPath: '/var/lib/limen/datasets', subPath: 'datasets' }
  { volumeName: 'dati', mountPath: '/var/lib/limen/reports', subPath: 'reports' }
  { volumeName: 'dati', mountPath: '/var/lib/limen/egms', subPath: 'egms-client' }
  { volumeName: 'dati', mountPath: '/data', subPath: 'geoserver' }
  { volumeName: 'dati', mountPath: '/var/lib/limen/mlruns', subPath: 'mlruns' }
  { volumeName: 'backup', mountPath: '/mnt/backup' }
]

// ── Secret ed env comuni ad api, core, mcp e job ───────────────────────
var baseSecrets = [
  { name: 'db-url', value: dbUrl }
  { name: 'mlflow-url', value: mlflowUrl }
  { name: 'tiles-password', value: tilesPassword }
  { name: 'installazione-token', value: installazioneToken }
]
var extraSecrets = [for e in extraEnv: { name: 'x-${toLower(replace(e.name, '_', '-'))}', value: e.value }]
var extraRefs = [for e in extraEnv: { name: e.name, secretRef: 'x-${toLower(replace(e.name, '_', '-'))}' }]

var baseEnv = [
  { name: 'DB__CONNECTION_STRING', secretRef: 'db-url' }
  { name: 'DB__TILES_PASSWORD', secretRef: 'tiles-password' }
  { name: 'SCORING__MLFLOW_TRACKING_URI', secretRef: 'mlflow-url' }
  { name: 'SCORING__MLFLOW_ARTIFACT_ROOT', value: 'file:///var/lib/limen/mlruns' }
  { name: 'INSTALLAZIONE__TOKEN', secretRef: 'installazione-token' }
  { name: 'OBJECT_STORE__BACKEND', value: 'filesystem' }
  { name: 'OBJECT_STORE__ROOT', value: '/var/lib/limen/objects' }
  { name: 'SCHEDULER__CACHE_CLEANUP', value: 'apscheduler' }
  { name: 'SCHEDULER__ENABLED', value: 'false' }
  { name: 'API__HOST', value: '0.0.0.0' }
  { name: 'API__PG_TILESERV_URL', value: 'http://${nome}-tiles' }
  { name: 'DATA_ROOT', value: dataRoot }
  { name: 'GEOSERVER_SHAPEFILE_DIR', value: '/data' }
  { name: 'REPORT__HTML_OUTPUT_DIR', value: '/var/lib/limen/reports/site' }
  { name: 'BACKUP__BACKEND', value: 'filesystem' }
  { name: 'BACKUP__ROOT', value: '/mnt/backup' }
  { name: 'BACKUP__CARTELLE', value: '/var/lib/limen/mlruns' }
  { name: 'LOG_JSON', value: 'true' }
]

var appSecrets = concat(baseSecrets, extraSecrets)
var appEnv = concat(baseEnv, extraRefs)

// limen-core non ha chiavi di modelli né prosa (LLM__PROVIDER=none), come nel
// compose: le chiavi di app.env gli sono tolte, non azzerate, perché Container
// Apps rifiuta una variabile che compare due volte.
var coreBlocked = [
  'ANTHROPIC_API_KEY', 'OPENAI_API_KEY', 'LLM__FEDELTA_ANTHROPIC_API_KEY'
  'LLM__LLAMACPP_API_KEY', 'LLM__OLLAMA_API_KEY'
]
var coreExtraRefs = [for e in filter(extraEnv, x => !contains(coreBlocked, x.name)): { name: e.name, secretRef: 'x-${toLower(replace(e.name, '_', '-'))}' }]
var coreEnv = concat(
  filter(baseEnv, x => x.name != 'SCHEDULER__ENABLED'),
  coreExtraRefs,
  [
    { name: 'DB__LAB_AGENTS_PASSWORD', secretRef: 'lab-agents-password' }
    { name: 'SCHEDULER__ENABLED', value: 'true' }
    { name: 'LLM__PROVIDER', value: 'none' }
    { name: 'LAB__PLANNER_ALLOWED', value: 'false' }
    { name: 'DB__COMMAND_TIMEOUT_SECONDS', value: '120' }
  ]
)

// ── Job `limen-cli`: ripristino, data-status, ogni comando a mano ───────
// Avviato a mano: scripts/_comune.sh (`esegui_job`) gli cambia la riga di
// comando con `job update --args`, che tiene env e volumi, poi lo avvia. Le
// override di `job start` no: sostituiscono il container, volumi compresi.
// Niente schedule qui, le cadenze restano nel core.
resource cli 'Microsoft.App/jobs@2024-03-01' = {
  name: '${nome}-cli'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      triggerType: 'Manual'
      replicaTimeout: 21600
      replicaRetryLimit: 0
      manualTriggerConfig: { parallelism: 1, replicaCompletionCount: 1 }
      secrets: appSecrets
    }
    template: {
      containers: [
        {
          name: 'limen'
          image: '${imagePrefix}api:${imageTag}'
          command: ['/bin/sh', '-c']
          args: ['limen data-status']
          env: concat(appEnv, [{ name: 'DB__COMMAND_TIMEOUT_SECONDS', value: '3600' }])
          resources: { cpu: json(coreCpu), memory: coreMemory }
          volumeMounts: mounts
        }
      ]
      volumes: volumes
    }
  }
  dependsOn: [envShare, envShareBackup, dbMlflow]
}

// ── App ──────────────────────────────────────────────────────────────────
resource api 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-api'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 8080, transport: 'http', allowInsecure: true }
      secrets: appSecrets
    }
    template: {
      containers: [
        {
          name: 'api'
          image: '${imagePrefix}api:${imageTag}'
          env: appEnv
          resources: { cpu: json(apiCpu), memory: apiMemory }
          volumeMounts: mounts
          probes: [
            { type: 'Liveness', httpGet: { path: '/health', port: 8080 }, periodSeconds: 30 }
            // Le migrazioni le applica limen-core al boot, l'API aspetta lo schema:
            // /ready tarda finché non hanno finito, e la prima volta su un dump
            // ripristinato sono minuti.
            {
              type: 'Readiness'
              httpGet: { path: '/ready', port: 8080 }
              periodSeconds: 15
              failureThreshold: 40
            }
            {
              type: 'Startup'
              httpGet: { path: '/health', port: 8080 }
              periodSeconds: 10
              failureThreshold: 60
            }
          ]
        }
      ]
      scale: {
        minReplicas: 1
        maxReplicas: apiMaxReplicas
        rules: [{ name: 'http', http: { metadata: { concurrentRequests: '50' } } }]
      }
      volumes: volumes
    }
  }
}

resource core 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-core'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: concat(appSecrets, [{ name: 'lab-agents-password', value: labAgentsPassword }])
    }
    template: {
      containers: [
        {
          name: 'core'
          image: '${imagePrefix}api:${imageTag}'
          command: ['limen', 'worker']
          env: coreEnv
          resources: { cpu: json(coreCpu), memory: coreMemory }
          volumeMounts: mounts
        }
      ]
      // UNA replica, fissa: `_sweep_lock` è un lock di processo.
      scale: { minReplicas: 1, maxReplicas: 1 }
      volumes: volumes
    }
  }
  dependsOn: [api]
}

// Tutta l'AI (narrativa, revisore di fedeltà, raccolta eventi, planner): senza
// ingress e senza le credenziali di tile, installazione e posta. Si collega
// come `limen_lab_agents`, di cui limen-core imposta la password al boot:
// finché non l'ha fatto, il container riparte da sé. Una replica, esplicita.
var labBlocked = ['INSTALLAZIONE__TOKEN', 'DB__TILES_PASSWORD', 'DB__LAB_PASSWORD', 'DB__LAB_AGENTS_PASSWORD', 'IOT__CITTADINI__DB_PASSWORD', 'NOTIFICATIONS__EMAIL__PASSWORD']
var labExtraSecrets = [for e in filter(extraEnv, x => !contains(labBlocked, x.name)): { name: 'x-${toLower(replace(e.name, '_', '-'))}', value: e.value }]
var labExtraRefs = [for e in filter(extraEnv, x => !contains(labBlocked, x.name)): { name: e.name, secretRef: 'x-${toLower(replace(e.name, '_', '-'))}' }]
var labAgentsSecrets = concat([{ name: 'db-url', value: labAgentsUrl }], labExtraSecrets)
var labAgentsEnv = concat(
  [
    { name: 'DB__CONNECTION_STRING', secretRef: 'db-url' }
    { name: 'SCHEDULER__ENABLED', value: 'false' }
    { name: 'LAB__PLANNER_ALLOWED', value: 'true' }
    { name: 'DB__COMMAND_TIMEOUT_SECONDS', value: '120' }
    { name: 'REPORT__HTML_OUTPUT_DIR', value: '/var/lib/limen/reports/site' }
    { name: 'LOG_JSON', value: 'true' }
  ],
  labExtraRefs
)

resource labAgents 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-lab-agents'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      secrets: labAgentsSecrets
    }
    template: {
      containers: [
        {
          name: 'lab-agents'
          // Stessa immagine e stesso tag di limen-core: scrive testo di servizio
          // pubblico contro lo schema che core ha appena migrato.
          image: '${imagePrefix}api:${imageTag}'
          command: ['limen', 'lab', 'agents']
          env: labAgentsEnv
          resources: { cpu: json(labAgentsCpu), memory: labAgentsMemory }
          volumeMounts: [
            { volumeName: 'dati', mountPath: '/var/lib/limen/datasets', subPath: 'datasets' }
            { volumeName: 'dati', mountPath: '/var/lib/limen/reports', subPath: 'reports' }
          ]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
      volumes: volumes
    }
  }
  dependsOn: [core]
}

resource tiles 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-tiles'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 7800, transport: 'http', allowInsecure: true }
      // tilesUrl contiene il parametro @secure tilesPassword: il linter non lo segue.
      #disable-next-line use-secure-value-for-secure-inputs
      secrets: [{ name: 'tiles-url', value: tilesUrl }]
    }
    template: {
      containers: [
        {
          name: 'tiles'
          image: tileservImage
          env: [
            { name: 'DATABASE_URL', secretRef: 'tiles-url' }
            { name: 'TS_HTTPHOST', value: '0.0.0.0' }
            { name: 'TS_HTTPPORT', value: '7800' }
          ]
          resources: { cpu: json('0.5'), memory: '1Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
    }
  }
}

resource web 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-web'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: false, targetPort: 80, transport: 'http', allowInsecure: true }
    }
    template: {
      containers: [
        {
          name: 'web'
          image: '${imagePrefix}web:${imageTag}'
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
          volumeMounts: [{ volumeName: 'dati', mountPath: '/usr/share/nginx/html/rilievo', subPath: 'tiles' }]
          probes: [{ type: 'Liveness', httpGet: { path: '/healthz', port: 80 }, periodSeconds: 30 }]
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 2 }
      volumes: [{ name: 'dati', storageType: 'AzureFile', storageName: 'dati', mountOptions: smb }]
    }
  }
}

// L'unico ingresso pubblico: Caddy con le rotte del compose, TLS lo fa
// l'ingress di Container Apps (certificato gestito sul dominio).
resource proxy 'Microsoft.App/containerApps@2024-03-01' = if (deployApps) {
  name: '${nome}-proxy'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 80, transport: 'http', allowInsecure: false }
    }
    template: {
      containers: [
        {
          name: 'caddy'
          image: caddyImage
          command: ['/bin/sh', '-c', 'printf "%s" "$CADDYFILE" > /etc/caddy/Caddyfile && exec caddy run --config /etc/caddy/Caddyfile --adapter caddyfile']
          env: [
            { name: 'CADDYFILE', value: loadTextContent('Caddyfile') }
            { name: 'LIMEN_NOME', value: nome }
          ]
          resources: { cpu: json('0.25'), memory: '0.5Gi' }
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 3 }
    }
  }
}

resource mcp 'Microsoft.App/containerApps@2024-03-01' = if (deployApps && deployMcp) {
  name: '${nome}-mcp'
  location: location
  tags: tag
  properties: {
    environmentId: env.id
    workloadProfileName: 'Consumption'
    configuration: {
      activeRevisionsMode: 'Single'
      ingress: { external: true, targetPort: 8766, transport: 'http', allowInsecure: false }
      secrets: concat(appSecrets, [{ name: 'mcp-admin-token', value: mcpAdminToken }])
    }
    template: {
      containers: [
        {
          name: 'mcp'
          image: '${imagePrefix}api:${imageTag}'
          command: ['limen', 'mcp-serve']
          env: concat(appEnv, [
            { name: 'LIMEN_MCP_TRANSPORT', value: 'http' }
            { name: 'MCP_ADMIN_TOKEN', secretRef: 'mcp-admin-token' }
            { name: 'MCP__DATI_APERTI', value: 'true' }
          ])
          resources: { cpu: json('0.5'), memory: '1Gi' }
          volumeMounts: mounts
        }
      ]
      scale: { minReplicas: 1, maxReplicas: 1 }
      volumes: volumes
    }
  }
}

output proxyFqdn string = deployApps ? proxy!.properties.configuration.ingress.fqdn : ''
output pgHost string = pgHost
output storageAccount string = st.name
output backupStorageAccount string = stBackup.name
output environment string = env.name
output cliJob string = cli.name
