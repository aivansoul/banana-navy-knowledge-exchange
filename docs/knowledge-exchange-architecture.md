# Banana Navy Knowledge exchange

## Objectif

La web app permet de capturer une idée depuis le téléphone, de la dicter quand
le navigateur le permet, puis de la déplacer dans un kanban. La capture n'est
pas dépendante de l'état du Mac : elle reste dans une file distante jusqu'à ce
que le Mac se reconnecte.

```mermaid
flowchart LR
  Phone[Web app sur le GSM] -->|texte ou dictée| Queue[(File distante privée)]
  Queue -->|polling sortant| Worker[Worker sur le Mac]
  Worker --> Inbox[Inbox.md dans Obsidian]
  Inbox --> Triage[Ollama local + triage]
  Triage --> Approval[Panneau d'approbation]
  Approval --> Notes[Notes structurées dans Obsidian]
  Approval --> Calendar[Calendar.app sur le Mac]
  Worker -->|statut| Queue
```

Le Mac ne reçoit aucune connexion entrante. Il interroge la file à intervalle
régulier dès qu'il est allumé et connecté. Si le Mac est éteint, rien n'est
perdu : l'idée reste dans la file distante.

## Ce qui est déjà préparé

- `webapp/` contient une PWA mobile-first dans le style Banana Navy : capture,
  dictée navigateur ou dictée du clavier, file locale de secours et kanban.
- `automation/remote_sync_worker.py` récupère les captures `queued`, les ajoute
  dans `07 - Inbox/Inbox.md`, les marque avec un identifiant distant idempotent,
  puis lance le triage local quand aucune proposition n'attend déjà une
  validation. Il surveille aussi les lignes `approved` et `active` pour ne pas
  perdre une approbation faite depuis le téléphone.
- `automation/obsidian_actions.py` applique les demandes approuvées : création
  de note structurée, ajout ou mise à jour historisée d'une note cible, et
  archivage réversible dans `99 - Archive` pour les demandes de suppression.
  Aucune suppression définitive n'est exécutée par défaut.
- Une demande agenda doit contenir une date et une heure. Le worker appelle
  `Calendar.app` uniquement dans ce cas, conserve l'identifiant de l'événement
  et écrit une erreur explicite dans la carte si le créneau manque ou si macOS
  refuse l'autorisation.
- `com.banananavy.remotesync.plist.example` fournit le service LaunchAgent à
  activer pour interroger la file Supabase depuis le Mac.

La PWA fonctionne déjà en mode local avec `localStorage`. Cela sert de preview
et de filet de sécurité, mais ce mode ne peut évidemment pas synchroniser un
téléphone quand le Mac est éteint.

## Contrat minimal de l'API distante

La web app et le worker partagent une API volontairement petite :

| Méthode | Route | Usage |
| --- | --- | --- |
| `GET` | `/ideas?status=queued&workspace_id=banana-navy` | récupérer les captures en attente |
| `GET` | `/ideas?status=approved&workspace_id=banana-navy` | récupérer les demandes à appliquer dans Obsidian |
| `GET` | `/ideas?status=active&workspace_id=banana-navy` | reprendre les calendriers en attente ou en erreur |
| `POST` | `/ideas` | créer une capture depuis le téléphone |
| `PATCH` | `/ideas/:id` | confirmer la réception par le Mac et modifier le kanban |

Une idée contient au minimum `id`, `raw_text`, `status`, `workspace_id`,
`created_at` et `updated_at`. Les états côté serveur peuvent être
`queued`, `received_by_mac`, `waiting_approval`, `approved`, `active`,
`done` ou `rejected`. Les détails de l'action et du calendrier sont également
conservés dans les colonnes optionnelles de la migration, ou dans un marqueur
technique dans `instructions` lorsque la migration distante n'est pas encore
appliquée.

## Mise en ligne recommandée

GitHub est adapté pour versionner et héberger le code de la PWA. Il ne doit pas
être utilisé comme base de données des idées. Il faut un projet distant privé,
avec authentification et règles d'accès par utilisateur, par exemple un projet
Supabase séparé de Banana Navy CRM et des voicebots. Les clés publiques peuvent
être utilisées dans la PWA avec des règles RLS ; une clé serveur ne doit jamais
être publiée dans `webapp/`.

La configuration actuellement retenue est :

1. Supabase `voicebots-commun` héberge la table dédiée `knowledge_exchange_ideas`.
2. Les règles RLS limitent les opérations à l'espace opaque de cette app.
3. La PWA utilise uniquement la clé Supabase publishable ; aucune clé serveur
   n'est publiée dans `webapp/`.
4. Le Mac interroge la même API en sortie et importe les idées dans Obsidian.
5. La publication statique se fera via GitHub Pages ; la base reste distincte
   du dépôt GitHub.
6. Le scénario à valider est : téléphone, Mac éteint, reconnexion, import dans
   Obsidian, triage, approbation.

Cette protection RLS est adaptée à un premier espace mono-utilisateur protégé
par une URL et un identifiant d'espace opaque. Pour un partage multi-utilisateur
ou une confidentialité forte, il faudra activer un fournisseur d'authentification
et rattacher les lignes à un utilisateur avant d'ouvrir l'app à d'autres personnes.

## Dictée

Le bouton `Dicter` utilise la reconnaissance vocale du navigateur lorsqu'elle
est exposée. Sur les téléphones où elle ne l'est pas, le champ reste utilisable
avec la dictée native du clavier : c'est le fallback le plus fiable et aucune
voix n'est envoyée par la PWA sans action explicite.
