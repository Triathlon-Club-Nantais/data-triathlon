# Infrastructure Azure — base de production

La base PostgreSQL de production vit sur **Azure Database for PostgreSQL —
Flexible Server**, dans la souscription « Abonnement TCN ». C'est la seule
ressource Azure du périmètre `data-triathlon` : le backend tourne sur Render,
le frontend sur Vercel, et l'observabilité passe par les journaux de ces deux
plateformes. Ce fichier décrit ce qui est **déjà en place** ; les procédures
d'exploitation vivent dans [`ci-cd.md`](ci-cd.md).

Les identifiants sensibles (subscription id, tenant id, IDs de ressources)
ne sont pas commités : le dépôt est public. Se les procurer via
`az account show` et `az resource show`, ou dans le portail Azure.

## Contrainte FinOps : facture proche de zéro

Le projet n'a **aucun budget** d'infrastructure. L'objectif est une facture
Azure, et plus largement d'hébergement (Render, Vercel, services tiers),
**proche de zéro**. Toute évolution d'infra privilégie donc les offres
gratuites ou déjà incluses, et chiffre explicitement tout coût récurrent
(SKU, stockage, sauvegarde géo-redondante, service externe) avant d'être
adoptée. Une issue qui touche à l'infra ou à Azure rappelle cette contrainte.

## Ce qui existe

| Ressource | Valeur | Note |
|---|---|---|
| Resource group | `TCN_Data_BDD` | France Central |
| Serveur | `tcndatabdd` | Flexible Server, PG 18.x |
| FQDN | `tcndatabdd.postgres.database.azure.com` | résolution IPv4 |
| SKU | `Standard_B1ms` (Burstable) | tag `env=prd` |
| `max_connections` | `50` (défaut Azure pour ce SKU) | 15 réservées réplication/monitoring → **35 connexions utilisateur**. Pas de pooler PgBouncer intégré sur Burstable. Base du dimensionnement `DB_POOL_SIZE`/`DB_MAX_OVERFLOW` (#585) |
| Stockage | 32 GiB Premium_LRS, auto-grow **désactivé** | 120 IOPS |
| Backup | 21 jours, **pas** de geo-redundant | |
| Haute disponibilité | Désactivée | mono-zone (zone 1) |
| Réseau | **Public network access = Enabled**, pas de VNet | firewall par règles |
| Auth | mot de passe seul (Azure AD auth désactivée) | admin : `data_admin_tcn` |
| TLS | `require_secure_transport=on`, `TLSv1.2` min | |

Une seule base applicative sur ce serveur (`postgres`) — les trois autres
(`azure_maintenance`, `azure_sys`) sont gérées par la plateforme.

**Une Function App** `coldstart-curl` (plan Flex Consumption, resource group
`TCN_data_Front`) porte quatre timers :

- le keep-warm (`Coldstart-curl`), toutes les 10 minutes de 7 h à 22 h 50 UTC :
  il appelle `GET /api/cron/keep-warm` sur le front Vercel de **production**
  seul, qui ping à son tour `/api/v1/health` du backend Render, avec
  `Authorization: Bearer $CRON_SECRET` (la route se ferme sur Vercel quand le
  secret manque, #1021). La preview n'est plus appelée depuis #1333 : suspendue
  chaque heure, un ping ne la réveille pas ;
- la veille Render, par `workflow_dispatch` de `render-sleep.yml` : coucher
  (23 h 15) et lever (2 h 15) de la production (#1010), coucher de la preview à
  la minute 45 de chaque heure (#1319).

Son code vit dans `infra/azure-functions/coldstart/` (rapatrié de l'ancien
dépôt `ColdStart-function-curl` par #1014) : rôle, App Settings, déploiement et
test local dans `infra/azure-functions/AGENTS.md`.

### Coût mesuré

Azure Cost Management, relevé du 12/10/2026 :

| Poste | Septembre | 1er au 12 octobre |
|---|---|---|
| PostgreSQL `tcndatabdd` (B1ms + 32 GiB) | 15,40 € | 5,81 € |
| Functions (temps d'exécution) | 0 € | 0 € (4 107 Go·s, dans l'octroi gratuit mensuel) |
| Stockage de la Function App | 0,24 € | 0,15 € |
| Log Analytics / App Insights | 0 € | 0 € (0,11 Go ingérés) |

La base est le seul poste notable, et il n'a pas de levier technique : B1ms est
la plus petite taille Burstable, 32 GiB le stockage minimal (Azure ne le réduit
pas), et l'arrêter pendant les 3 h de veille de la production ne rendrait
qu'environ 1,50 € par mois, au prix d'un redémarrage à ordonner avant le lever
du backend. Une offre Azure pour associations, si le club y est éligible,
serait le seul moyen de ramener la facture à zéro.

### Budgets et alertes (#1369)

Tout part par e-mail aux **trois mêmes destinataires** : la boîte du
secrétariat `secretaire@triathlonclubnantais.onmicrosoft.com` et les adresses
personnelles des deux mainteneurs. Elles ne sont pas reproduites ici (dépôt
public) : la liste de référence est celle de `Monthly_budget_TCN_credit`, à
lire par `az consumption budget list -o json`. Un changement de destinataire se
répète sur les deux budgets, l'alerte d'anomalie et le groupe d'actions.

| Objet | Nom | Déclenchement |
|---|---|---|
| Budget de l'abonnement | `Monthly_budget_TCN_credit` | 120 €/mois : 50 % réel, 80 % et 100 % prévisionnel |
| Budget de l'abonnement | `Monthly_budget_TCN_low` | 25 €/mois : 100 % réel et 100 % prévisionnel. Voit une dérive d'une dizaine d'euros au-dessus des ~15,6 € habituels |
| Alerte d'anomalie Cost Management (`InsightAlert`) | `daily-anomaly-tcn` | détection quotidienne native, vue `ms:DailyAnomalyByResourceGroup` |
| Alerte métrique Azure Monitor | `tcndatabdd-storage-80` (RG `TCN_Data_BDD`) | `storage_percent` moyen > 80 % sur 1 h, évaluée toutes les heures, sévérité 2. Le disque est fixe (auto-grow désactivé) : plein, il arrête la base. 13,9 % à la création (24/10/2026) |
| Groupe d'actions | `ag-tcn-email` (RG `TCN_Data_BDD`) | e-mails seuls, porte l'alerte métrique |

**Coût : 0 €.** Budgets et alertes d'anomalie sont gratuits ; Azure Monitor
offre 10 séries temporelles de règles métriques par mois, et l'alerte de
stockage en surveille une seule (aucune autre règle métrique sur
l'abonnement) ; les 1 000 premiers e-mails de notification du mois sont
gratuits. Pas de relais Slack : il demanderait une Logic App ou un webhook,
hors budget zéro.

Les deux budgets et l'alerte d'anomalie **expirent le 31/05/2030** : les
prolonger avant cette date.

Relire l'ensemble (le nom de l'abonnement contient une espace insécable,
passer son ID) :

```bash
S=<subscription-id>
az consumption budget list --subscription "$S" -o json
az rest --method get --url "https://management.azure.com/subscriptions/$S/providers/Microsoft.CostManagement/scheduledActions?api-version=2023-11-01"
az monitor metrics alert list --subscription "$S" -o table
az monitor action-group show --subscription "$S" -g TCN_Data_BDD -n ag-tcn-email
```

## Tenant Entra External ID (#1323)

Un tenant **externe** (`Microsoft.AzureActiveDirectory/ciamDirectories`,
rattaché au groupe `TCN_Data_BDD`) porte la connexion des adhérents par Google
ou par code e-mail. Décrit dans le dépôt : `infra/entra-external-id/main.bicep`
pour le tenant, `configure-tenant.sh` (Microsoft Graph) pour l'application, le
fournisseur Google et le parcours d'inscription. **0 €** jusqu'à 50 000
utilisateurs actifs par mois ; domaine personnalisé, SMS et *client
credentials* sont payants et exclus. Ordre de déploiement, étape manuelle du
client Google et constat à mener avant production :
`infra/entra-external-id/AGENTS.md`. Pas encore déployé à l'écriture.

## Ce que le réseau public change

Le serveur n'est **pas** dans un VNet privé : c'est le pare-feu applicatif du
serveur — une liste de règles CIDR — qui décide ce qui entre. C'est ce qui rend
possible l'ouverture *just-in-time* d'une IP par un runner GitHub Actions (voir
[`ci-cd.md`](ci-cd.md) §« Batches de production »).

Ce n'est pas un modèle qu'on ouvrirait par défaut sur une base d'adhérents,
mais il n'a rien de spécifique à cette feature — c'est la configuration en
place depuis la création du serveur, et Render s'y branche déjà par le même
mécanisme.

## Règles de firewall en place

Les valeurs de plages IP viennent de la documentation Render (« Outbound IPs »
pour Frankfurt) et **ne sont pas stables dans le temps** : Render peut
renuméroter, à charge pour l'exploitation de suivre. La vérité fait foi est
`az postgres flexible-server firewall-rule list -g TCN_Data_BDD -s tcndatabdd`.

| Nom | Portée | Objet |
|---|---|---|
| `render_inbound_p1` | plage /24 des sorties Render | backend prod |
| `render_indound_p2` | plage /24 des sorties Render | backend prod (typo dans le nom, à garder tant qu'aucune règle ne dépend d'elle par nom) |
| `ClientIPAddress_*` | IP unique | postes de dev, ajoutées à la volée |

**Convention pour les règles ajoutées par un workflow** : le nom porte le
`run_id` GitHub, préfixé par la source. Par exemple `gh-batch-<run_id>` pour
les ouvertures créées par `.github/workflows/batch.yml`. Cela rend chaque règle
imputable à une exécution précise et permet un nettoyage par filtre sans
ambiguïté :

```bash
az postgres flexible-server firewall-rule list -g TCN_Data_BDD -s tcndatabdd \
  --query "[?starts_with(name, 'gh-batch-')]" -o table
```

**Purge automatique** (#1073) : avant de créer sa règle, `batch.yml` supprime
toute règle `gh-batch-*` qui ne porte pas son propre `run_id`. Une règle survit
quand un run est tué avant son step de fermeture (annulation, runner perdu) ;
elle laissait une IP de runner ouverte jusqu'au nettoyage manuel. La purge est
sûre parce que la concurrence `batch-production` sérialise les runs : aucune
autre règle `gh-batch-*` n'est alors en usage. Le rôle custom porte déjà
`firewallRules/{read,delete}`.

## Identités gérées pour GitHub Actions (#243)

Cinq objets Azure existent pour permettre au workflow `batch.yml` d'ouvrir et
refermer une règle firewall sur `tcndatabdd` sans porter de secret long-lived.
Tous sont dans le tier Entra ID Free — aucun coût, aucune ressource facturée.

| # | Type | Nom / ID | Portée |
|---|---|---|---|
| 1 | App registration | `gh-batch-data-triathlon` | tenant Entra ID de la souscription |
| 2 | Service principal | même `appId` que ci-dessus | tenant |
| 3 | Federated credential | `gh-batch-production` | subject `repo:Triathlon-Club-Nantais/data-triathlon:environment:batch-production` |
| 4 | Rôle custom | `PG Firewall Rule Writer (tcndatabdd)` | serveur `tcndatabdd` uniquement |
| 5 | Role assignment | rôle #4 → SP #2 | serveur `tcndatabdd` uniquement |

Le rôle custom porte trois actions et rien de plus :
`Microsoft.DBforPostgreSQL/flexibleServers/firewallRules/{read,write,delete}`.
Le service principal ne peut donc rien lire ni écrire dans la base, rien
toucher au réseau, au serveur, ou aux autres ressources du RG.

**Aucun secret client** n'est attaché à l'app registration : la
confiance passe uniquement par le federated credential, dont le `subject`
exige — chaîne pour chaîne — que le jeton GitHub vienne d'un job qui
déclare l'environment `batch-production` sur ce repo. Un fork malveillant, ou
un job sur un autre environment, n'obtient rien. Le `subject` ne nomme pas la
branche : c'est la politique de branche de l'environment, bornée à `main`
(#903, `ci-cd.md` § « Deux environments dédiés »), qui empêche un job d'une
autre ref de déclarer `batch-production`. C'est elle, le vrai verrou.

Les valeurs `AZURE_CLIENT_ID`, `AZURE_TENANT_ID` et `AZURE_SUBSCRIPTION_ID`
sont posées comme secrets d'environment côté GitHub (voir
[`ci-cd.md`](ci-cd.md) § « Batches de production »). Elles se retrouvent à
tout moment via :

```bash
az ad app list --display-name gh-batch-data-triathlon --query "[].appId" -o tsv
az account show --query "{tenant:tenantId, subscription:id}" -o table
```

**Rollback complet.** Supprimer l'app registration met en cascade le SP, le
federated credential et le role assignment. Le rôle custom se supprime à
part.

```bash
az ad app delete --id <appId>
az role definition delete --name "PG Firewall Rule Writer (tcndatabdd)"
```

## Autres identités Azure

Les seules autres identités présentes sont celles des humains qui font
`az login`. Aucun autre *service principal* dédié `data-triathlon` n'existe.

## Ce qui n'est *pas* fait par Azure

- **Migrations SQL** — pilotées par Alembic depuis l'application (`uv run alembic upgrade head`).
- **Backups applicatifs** — les 21 jours de rétention Azure sont un filet, pas une politique de sauvegarde applicative.
  La politique de confidentialité annonce cette durée (une donnée effacée reste au plus 21 jours dans les sauvegardes) :
  changer l'une sans l'autre la rend fausse. Toute restauration rejoue les effacements
  (`docs/ci-cd.md`, « Dernier recours : restaurer la base Azure »).
- **Rotation du mot de passe admin** — manuelle, sans planification.
- **Réplique de lecture** — capacité disponible (`replicaCapacity: 5`) mais aucune réplique créée.
