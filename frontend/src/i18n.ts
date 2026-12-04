import { createContext, createElement, useCallback, useContext, useMemo, useState, type ReactNode } from "react";

export const LANGUAGE_STORAGE_KEY = "nexus.language";

export type Language = "en" | "es";

type Vars = Record<string, string | number>;

// Each entry is [English, Spanish]. Stored API values are not listed here.
const messages = {
  "shell.skip": ["Skip to content", "Saltar al contenido"],
  "shell.brand": ["Local command center", "Centro de mando local"],
  "shell.modules": ["Modules", "Módulos"],
  "shell.menu": ["Menu", "Menú"],
  "shell.expand": ["Expand", "Expandir"],
  "shell.collapse": ["Collapse", "Contraer"],
  "shell.search": ["Search", "Buscar"],
  "shell.alerts": ["Alerts", "Alertas"],
  "shell.backendOffline": ["Backend offline", "Backend sin conexión"],
  "shell.connecting": ["Connecting", "Conectando"],
  "shell.backendDown": ["The backend is not responding. Start it and refresh this page.", "El backend no responde. Inícialo y recarga esta página."],
  "shell.remoteWarning": ["NEXUS is allowed to bind beyond loopback. There is no account system. Keep that host trusted.", "NEXUS puede escuchar fuera de loopback. No hay sistema de cuentas. Mantén ese equipo como de confianza."],
  "shell.loading": ["Loading module…", "Cargando módulo…"],
  "shell.confirmTitle": ["Confirm action", "Confirmar acción"],
  "shell.cancel": ["Cancel", "Cancelar"],
  "shell.confirm": ["Confirm", "Confirmar"],
  "shell.missing": ["That page is not part of NEXUS.", "Esa página no forma parte de NEXUS."],
  "shell.tokenTitle": ["NEXUS token", "Token de NEXUS"],
  "shell.tokenHelp": ["This server requires the token from NEXUS_AUTH_TOKEN. It stays in a same-site cookie.", "Este servidor exige el token de NEXUS_AUTH_TOKEN. Se guarda en una cookie del mismo sitio."],
  "shell.token": ["Token", "Token"],
  "shell.tokenInvalid": ["Use a token without spaces or semicolons.", "Usa un token sin espacios ni punto y coma."],
  "shell.continue": ["Continue", "Continuar"],
  "shell.notifications": ["Notifications", "Notificaciones"],
  "shell.close": ["Close", "Cerrar"],
  "shell.noNotifications": ["No notifications yet.", "Aún no hay notificaciones."],
  "shell.palette": ["Command palette", "Paleta de comandos"],
  "shell.palettePlaceholder": ["Jump to a module or search local records", "Ir a un módulo o buscar registros locales"],
  "shell.noMatches": ["No matches.", "Sin coincidencias."],

  "nav.overview": ["Overview", "Resumen"],
  "nav.hardware": ["Hardware", "Hardware"],
  "nav.system": ["System", "Sistema"],
  "nav.network": ["Network", "Red"],
  "nav.security": ["Security", "Seguridad"],
  "nav.ai": ["AI", "IA"],
  "nav.voice": ["Voice", "Voz"],
  "nav.game": ["Game", "Juego"],
  "nav.research": ["Research", "Investigación"],
  "nav.media": ["Media", "Medios"],
  "nav.settings": ["Settings", "Configuración"],

  "common.unavailable": ["Unavailable", "No disponible"],
  "common.collecting": ["Collecting", "Recopilando"],
  "common.recentSamples": ["Recent samples", "Muestras recientes"],
  "common.unknown": ["unknown", "desconocido"],

  "status.ok": ["ok", "correcto"],
  "status.degraded": ["degraded", "degradado"],
  "status.unavailable": ["unavailable", "no disponible"],
  "status.running": ["running", "en ejecución"],
  "status.completed": ["completed", "completado"],
  "status.failed": ["failed", "fallido"],
  "status.WARNING": ["WARNING", "AVISO"],
  "status.CRITICAL": ["CRITICAL", "CRÍTICO"],
  "status.queued": ["queued", "en cola"],
  "status.active": ["active", "activo"],
  "status.inactive": ["inactive", "inactivo"],

  "dashboard.lede": ["Live host data from this machine. Unsupported sensors stay marked unavailable.", "Datos en vivo de este equipo. Los sensores no compatibles siguen marcados como no disponibles."],
  "dashboard.health": ["Health", "Estado"],
  "dashboard.reachable": ["Reachable", "Accesible"],
  "dashboard.statusLine": ["Status {status}", "Estado {status}"],
  "dashboard.bindHost": ["Bind host {host}", "Escucha en {host}"],
  "dashboard.remote": ["Remote {state}", "Remoto {state}"],
  "dashboard.enabled": ["enabled", "activado"],
  "dashboard.disabled": ["disabled", "desactivado"],
  "dashboard.time": ["Time {time}", "Hora {time}"],
  "dashboard.notReachable": ["Not reachable", "No accesible"],
  "dashboard.backendDown": ["The backend is not responding.", "El backend no responde."],
  "dashboard.waiting": ["Waiting for a sample", "Esperando una muestra"],
  "dashboard.cpu": ["CPU", "CPU"],
  "dashboard.memory": ["Memory", "Memoria"],
  "dashboard.cores": ["{count} cores", "{count} núcleos"],
  "dashboard.memoryOf": ["{used} of {total}", "{used} de {total}"],
  "dashboard.battery": ["Battery", "Batería"],
  "dashboard.statusUnavailable": ["Status unavailable", "Estado no disponible"],
  "dashboard.noBattery": ["No battery detected.", "No se detectó batería."],
  "dashboard.alerts": ["Recent alerts", "Alertas recientes"],
  "dashboard.noAlerts": ["No alerts.", "No hay alertas."],
  "dashboard.disks": ["Disks", "Discos"],
  "dashboard.noDisks": ["No mounted filesystems reported.", "No se informaron sistemas de archivos montados."],
  "dashboard.mount": ["Mount", "Montaje"],
  "dashboard.used": ["Used", "Usado"],
  "dashboard.extraMounts": ["(+{count} mounts)", "(+{count} montajes)"],
  "dashboard.modules": ["Modules", "Módulos"],
  "dashboard.modulesOk": ["{ok}/{total} ok", "{ok}/{total} correctos"],
  "dashboard.widget.health": ["health", "estado"],
  "dashboard.widget.cpu": ["cpu", "cpu"],
  "dashboard.widget.memory": ["memory", "memoria"],
  "dashboard.widget.disks": ["disks", "discos"],
  "dashboard.widget.battery": ["battery", "batería"],
  "dashboard.widget.notifications": ["notifications", "alertas"],
  "dashboard.widget.modules": ["modules", "módulos"],

  "hardware.live": ["Live samples while this page is open.", "Muestras en vivo mientras esta página está abierta."],
  "hardware.connecting": ["Connecting to the live feed.", "Conectando con el flujo en vivo."],
  "hardware.cpu": ["CPU", "CPU"],
  "hardware.memory": ["Memory", "Memoria"],
  "hardware.battery": ["Battery", "Batería"],
  "hardware.noBattery": ["No battery detected.", "No se detectó batería."],
  "hardware.gpu": ["GPU utility", "Utilidad de GPU"],
  "hardware.gpuUnavailable": ["GPU vendor data is unavailable.", "No hay datos del fabricante de la GPU."],
  "hardware.temperatures": ["Temperatures", "Temperaturas"],
  "hardware.noTemps": ["No hwmon temperature inputs were readable.", "No se pudieron leer entradas de temperatura de hwmon."],
  "hardware.network": ["Network counters", "Contadores de red"],
  "hardware.interface": ["Interface", "Interfaz"],
  "hardware.receive": ["Receive", "Recepción"],
  "hardware.send": ["Send", "Envío"],

  "system.lede": ["Read-only Linux status. Diagnostics run only from a fixed allowlist.", "Estado de Linux de solo lectura. Los diagnósticos solo se ejecutan desde una lista fija."],
  "system.distribution": ["Distribution", "Distribución"],
  "system.uptime": ["Uptime", "Tiempo activo"],
  "system.memory": ["Memory", "Memoria"],
  "system.cores": ["{count} cores", "{count} núcleos"],
  "system.processes": ["Processes", "Procesos"],
  "system.visible": ["{count} visible", "{count} visibles"],
  "system.pid": ["PID", "PID"],
  "system.name": ["Name", "Nombre"],
  "system.rss": ["RSS", "RSS"],
  "system.services": ["Services", "Servicios"],
  "system.scopeUser": ["User", "Usuario"],
  "system.scopeSystem": ["System", "Sistema"],
  "system.unit": ["Unit", "Unidad"],
  "system.state": ["State", "Estado"],
  "system.description": ["Description", "Descripción"],
  "system.diagnostics": ["Diagnostics", "Diagnósticos"],
  "system.diagnosticsHint": ["Run a listed command. The page sends the command id, not a shell string.", "Ejecuta un comando de la lista. La página envía el id del comando, no una cadena de shell."],
  "system.journal": ["User journal", "Diario del usuario"],
  "system.noLines": ["No lines.", "No hay líneas."],

  "network.lede": ["Interfaces are local. Active checks stay inside a private allowlist you configure.", "Las interfaces son locales. Las comprobaciones activas se quedan dentro de una lista privada que configuras."],
  "network.interfaces": ["Interfaces", "Interfaces"],
  "network.gateway": ["Gateway: {gateway}{via}", "Puerta de enlace: {gateway}{via}"],
  "network.notReported": ["not reported", "no informada"],
  "network.viaSuffix": [" via {device}", " por {device}"],
  "network.name": ["Name", "Nombre"],
  "network.state": ["State", "Estado"],
  "network.addresses": ["Addresses", "Direcciones"],
  "network.none": ["none", "ninguna"],
  "network.allowlist": ["Private allowlist", "Lista privada permitida"],
  "network.cidrLines": ["One CIDR per line", "Un CIDR por línea"],
  "network.saveAllowlist": ["Save allowlist", "Guardar lista"],
  "network.allowlistSaved": ["Allowlist saved.", "Lista guardada."],
  "network.targets": ["Connectivity targets", "Destinos de conectividad"],
  "network.host": ["Host", "Equipo"],
  "network.port": ["Port", "Puerto"],
  "network.label": ["Label", "Etiqueta"],
  "network.addTarget": ["Add target", "Añadir destino"],
  "network.checkTargets": ["Check saved targets", "Comprobar destinos guardados"],
  "network.noTargets": ["No targets saved.", "No hay destinos guardados."],
  "network.diagnose": ["Single diagnostic", "Diagnóstico individual"],
  "network.privateIp": ["Private IP", "IP privada"],
  "network.tcpPort": ["TCP port", "Puerto TCP"],
  "network.checkAddress": ["Check address", "Comprobar dirección"],
  "network.open": ["Open, {ms} ms", "Abierto, {ms} ms"],
  "network.closed": ["Closed or unreachable ({error})", "Cerrado o inalcanzable ({error})"],
  "network.discovery": ["Range discovery", "Descubrimiento de rango"],
  "network.discoveryHint": ["Limited to 256 private addresses and ports 80 and 443. Requires confirmation.", "Limitado a 256 direcciones privadas y a los puertos 80 y 443. Requiere confirmación."],
  "network.cidr": ["CIDR", "CIDR"],
  "network.discover": ["Discover", "Descubrir"],
  "network.confirmDiscover": ["Discover open TCP ports in {cidr}?", "¿Descubrir puertos TCP abiertos en {cidr}?"],
  "network.checked": ["Checked {checked} addresses, {open} responded.", "Se comprobaron {checked} direcciones, {open} respondieron."],
  "network.devices": ["Recorded devices", "Dispositivos registrados"],
  "network.emptyDevices": ["No devices recorded yet. Only hosts that accepted a connection are stored.", "Aún no hay dispositivos. Solo se guardan los equipos que aceptaron una conexión."],
  "network.address": ["Address", "Dirección"],
  "network.ports": ["Ports", "Puertos"],

  "security.lede": ["CVE records come from NVD. The newest publications load with this page. This module does not scan your machine for exploits.", "Los registros CVE vienen de NVD. Las publicaciones más recientes se cargan con esta página. Este módulo no analiza tu equipo en busca de exploits."],
  "security.keyword": ["Keyword", "Palabra clave"],
  "security.cveId": ["CVE ID", "ID de CVE"],
  "security.severity": ["Severity", "Gravedad"],
  "security.any": ["Any", "Cualquiera"],
  "security.search": ["Search NVD", "Buscar en NVD"],
  "security.cached": [" · cached", " · en caché"],
  "security.noMatches": ["No matching CVEs.", "Ningún CVE coincide."],
  "security.unscored": ["Unscored", "Sin puntuación"],
  "security.published": ["Published {published} · Updated {updated}", "Publicado {published} · Actualizado {updated}"],
  "security.nvdRecord": ["NVD record", "Ficha de NVD"],
  "security.reference": ["Reference", "Referencia"],
  "security.save": ["Save to watchlist", "Guardar en la lista"],
  "security.latest": ["Latest CVEs", "Últimos CVE"],
  "security.loadingLatest": ["Loading the latest CVEs.", "Cargando los últimos CVE."],
  "security.nonePublished": ["No recent CVEs were published.", "No se publicaron CVE recientes."],
  "security.newestCount": ["{count} newest publications from NVD.", "{count} publicaciones más recientes de NVD."],
  "security.expand": ["Expand", "Expandir"],
  "security.collapse": ["Collapse", "Contraer"],
  "security.loadMore": ["Load 10 more", "Cargar 10 más"],
  "security.watchlist": ["Watchlist", "Lista de seguimiento"],
  "security.emptyWatch": ["Nothing saved locally.", "Nada guardado en local."],
  "security.remove": ["Remove", "Quitar"],
  "security.level.LOW": ["LOW", "BAJA"],
  "security.level.MEDIUM": ["MEDIUM", "MEDIA"],
  "security.level.HIGH": ["HIGH", "ALTA"],
  "security.level.CRITICAL": ["CRITICAL", "CRÍTICA"],

  "ai.lede": ["Ollama is optional. Tools are read-only and never include a shell.", "Ollama es opcional. Las herramientas son de solo lectura y nunca incluyen una shell."],
  "ai.provider": ["Provider", "Proveedor"],
  "ai.reachable": ["Reachable", "Accesible"],
  "ai.unavailable": ["Unavailable", "No disponible"],
  "ai.providerHint": ["{reason} Start Ollama locally if you want to run a model. NEXUS will not download weights.", "{reason} Inicia Ollama en local si quieres ejecutar un modelo. NEXUS no descargará los pesos."],
  "ai.noModels": ["No local models reported.", "No se informaron modelos locales."],
  "ai.task": ["Task", "Tarea"],
  "ai.model": ["Model", "Modelo"],
  "ai.profile": ["Profile", "Perfil"],
  "ai.prompt": ["Prompt", "Prompt"],
  "ai.run": ["Run task", "Ejecutar tarea"],
  "ai.clock": ["Run clock tool", "Ejecutar herramienta de reloj"],
  "ai.clockHint": ["It returns the current UTC time.", "Devuelve la hora UTC actual."],
  "ai.clockResult": ["Clock tool returned {utc}.", "La herramienta de reloj devolvió {utc}."],
  "ai.tasks": ["Tasks", "Tareas"],
  "ai.noTasks": ["No tasks yet.", "Aún no hay tareas."],
  "ai.cancel": ["Cancel", "Cancelar"],
  "ai.profiles": ["Profiles", "Perfiles"],
  "ai.tools": ["tools {list}", "herramientas {list}"],
  "ai.toolsNone": ["none", "ninguna"],
  "ai.delete": ["Delete", "Eliminar"],
  "ai.deleteConfirm": ["Delete profile {name}?", "¿Eliminar el perfil {name}?"],
  "ai.deleteModel": ["Delete {name}", "Eliminar {name}"],
  "ai.deleteModelConfirm": ["Delete model {name}?", "¿Eliminar el modelo {name}?"],
  "ai.name": ["Name", "Nombre"],
  "ai.instructions": ["Instructions", "Instrucciones"],
  "ai.create": ["Create profile", "Crear perfil"],

  "game.lede": ["Minecraft Java profiles. NEXUS starts only the process it owns and never deletes worlds.", "Perfiles de Minecraft Java. NEXUS solo inicia el proceso que posee y nunca borra mundos."],
  "game.new": ["New profile", "Nuevo perfil"],
  "game.name": ["Name", "Nombre"],
  "game.directory": ["Server directory", "Directorio del servidor"],
  "game.jar": ["JAR file name", "Nombre del archivo JAR"],
  "game.java": ["Java executable", "Ejecutable de Java"],
  "game.save": ["Save profile", "Guardar perfil"],
  "game.empty": ["No server profiles yet. Java is required before a server can start.", "Aún no hay perfiles de servidor. Hace falta Java antes de poder iniciar uno."],
  "game.running": ["Running", "En ejecución"],
  "game.stopped": ["Stopped", "Detenido"],
  "game.uptime": ["Uptime {uptime} · RSS {rss}", "Tiempo activo {uptime} · RSS {rss}"],
  "game.console": ["Console", "Consola"],
  "game.start": ["Start", "Iniciar"],
  "game.stop": ["Stop", "Detener"],
  "game.backup": ["Backup", "Copia"],
  "game.startConfirm": ["Start {name}?", "¿Iniciar {name}?"],
  "game.stopConfirm": ["Stop {name}?", "¿Detener {name}?"],
  "game.backupConfirm": ["Create a backup of {name}?", "¿Crear una copia de {name}?"],
  "game.consoleTitle": ["Console · {name}", "Consola · {name}"],
  "game.consoleHint": ["Output is available after NEXUS starts the server in this session.", "La salida está disponible después de que NEXUS inicie el servidor en esta sesión."],
  "game.noOutput": ["No output yet.", "Aún no hay salida."],
  "game.command": ["Command", "Comando"],
  "game.send": ["Send", "Enviar"],

  "voice.lede": ["Local voice control. Actions run after you finish speaking.", "Control por voz local. Las acciones se ejecutan cuando terminas de hablar."],
  "voice.status": ["Status", "Estado"],
  "voice.device": ["Microphone", "Micrófono"],
  "voice.sink": ["Output", "Salida"],
  "voice.planner": ["Planner", "Planificador"],
  "voice.stt": ["Speech to text", "Voz a texto"],
  "voice.tts": ["Voice", "Voz de salida"],
  "voice.wake": ["Wake", "Activación"],
  "voice.noDevice": ["No capture device.", "No hay dispositivo de captura."],
  "voice.plannerDown": ["The planner is not reachable.", "El planificador no está disponible."],
  "voice.ttsDown": ["Spoken replies are unavailable; the text stays on screen.", "Las respuestas habladas no están disponibles; el texto sigue en pantalla."],
  "voice.wakeMissing": ["Wake model file is not installed.", "No está instalado el modelo de activación."],
  "voice.wakePresent": ["Wake model present.", "Modelo de activación presente."],
  "voice.wakePhrase": ["Say oye nexus", "Di oye nexus"],
  "voice.enable": ["Enable", "Activar"],
  "voice.disable": ["Disable", "Desactivar"],
  "voice.hold": ["Hold to talk", "Mantén para hablar"],
  "voice.holding": ["Listening…", "Escuchando…"],
  "voice.stop": ["Stop", "Parar"],
  "voice.transcript": ["Transcript", "Transcripción"],
  "voice.partial": ["Partial", "Parcial"],
  "voice.stable": ["Stable", "Estable"],
  "voice.final": ["Final", "Final"],
  "voice.empty": ["Nothing yet.", "Todavía nada."],
  "voice.plan": ["Plan", "Plan"],
  "voice.noPlan": ["No plan yet.", "Aún no hay plan."],
  "voice.speculative": ["Speculative", "Especulativo"],
  "voice.committed": ["Committed", "Confirmado"],
  "voice.executing": ["Executing", "Ejecutando"],
  "voice.prepared": ["prepared", "preparado"],
  "voice.confirm": ["Confirmation needed", "Hace falta confirmación"],
  "voice.approve": ["Approve", "Aprobar"],
  "voice.approved": ["Approved", "Aprobado"],
  "voice.results": ["Last tool results", "Últimos resultados"],
  "voice.noResults": ["No tool has run yet.", "Todavía no se ha ejecutado ninguna herramienta."],
  "voice.latency": ["Latency", "Latencia"],
  "voice.partialDelay": ["partial", "parcial"],
  "voice.plannerDelay": ["planner", "planificador"],
  "voice.actionDelay": ["speech end to action", "fin de voz a acción"],
  "voice.selectors": ["Models", "Modelos"],
  "voice.profile": ["Profile", "Perfil"],
  "voice.save": ["Save models", "Guardar modelos"],
  "voice.resources": ["Resources", "Recursos"],
  "voice.state.OFF": ["Standby", "En espera"],
  "voice.state.ARMED": ["Ready", "Listo"],
  "voice.state.CAPTURING": ["Listening", "Escuchando"],
  "voice.state.FINALIZING": ["Working", "Procesando"],
  "voice.state.SPEAKING": ["Speaking", "Hablando"],
  "voice.state.CONVERSATION": ["In conversation", "En conversación"],
  "voice.state.STOPPED": ["Stopped", "Detenido"],
  "voice.plan.SPECULATIVE": ["Preparing", "Preparando"],
  "voice.plan.INVALIDATED": ["Changed", "Ha cambiado"],
  "voice.plan.AWAITING_CONFIRMATION": ["Needs you", "Te necesita"],
  "voice.plan.COMMITTED": ["Ready", "Listo"],
  "voice.plan.EXECUTING": ["Doing it", "En marcha"],
  "voice.plan.COMPLETED": ["Done", "Hecho"],
  "voice.plan.FAILED": ["Failed", "Falló"],
  "voice.plan.CANCELLED": ["Cancelled", "Cancelado"],
  "voice.heard": ["Heard", "Oído"],
  "voice.reply": ["Reply", "Respuesta"],
  "voice.willDo": ["Next", "Siguiente"],
  "voice.log": ["Log", "Registro"],
  "voice.armFirst": ["Turn it on to talk.", "Actívalo para hablar."],

  "research.lede": ["A local notebook for a research project: a title, the questions you are trying to answer, and sources you add by hand (title, optional URL, notes). The Markdown export is built only from what you stored. NEXUS does not fetch the web and does not invent citations.", "Un cuaderno local para un proyecto de investigación: un título, las preguntas que intentas responder y las fuentes que añades a mano (título, URL opcional, notas). La exportación Markdown se construye solo con lo que guardaste. NEXUS no consulta la web ni inventa citas."],
  "research.new": ["New project", "Nuevo proyecto"],
  "research.create": ["Create", "Crear"],
  "research.projects": ["Projects", "Proyectos"],
  "research.empty": ["No projects yet. Create one, then add questions and sources.", "Aún no hay proyectos. Crea uno y luego añade preguntas y fuentes."],
  "research.delete": ["Delete", "Eliminar"],
  "research.deleteConfirm": ["Delete {title}?", "¿Eliminar {title}?"],
  "research.questions": ["Questions", "Preguntas"],
  "research.question": ["Question", "Pregunta"],
  "research.addQuestion": ["Add question", "Añadir pregunta"],
  "research.sources": ["Sources", "Fuentes"],
  "research.urlMissing": ["URL not recorded", "URL no registrada"],
  "research.retrieved": ["Retrieved {when}", "Consultado {when}"],
  "research.notRecorded": ["not recorded", "no registrado"],
  "research.sourceTitle": ["Source title", "Título de la fuente"],
  "research.url": ["URL, optional", "URL, opcional"],
  "research.notes": ["Notes", "Notas"],
  "research.retrievedNow": ["I retrieved this source now", "He consultado esta fuente ahora"],
  "research.addSource": ["Add source", "Añadir fuente"],
  "research.download": ["Download Markdown", "Descargar Markdown"],

  "media.lede": ["A local place to keep video ideas and videos: a title, whether it is still an idea or a video, where it is in production, and an optional date on the calendar. The backlog is that list, and the calendar shows items with a planned date in the month you type. Metrics are numbers you paste yourself from a spreadsheet: NEXUS does not connect to YouTube, and an empty cell stays empty and is not treated as zero.", "Un sitio local para guardar ideas de vídeo y vídeos: un título, si sigue siendo una idea o ya es un vídeo, en qué punto de la producción está y una fecha opcional en el calendario. La lista de pendientes es esa lista, y el calendario muestra los elementos con fecha prevista en el mes que escribes. Las métricas son números que pegas tú desde una hoja de cálculo: NEXUS no se conecta a YouTube, y una celda vacía sigue vacía y no se trata como cero."],
  "media.titleField": ["Title", "Título"],
  "media.kind": ["Idea or video", "Idea o vídeo"],
  "media.kind.idea": ["Still an idea", "Sigue siendo una idea"],
  "media.kind.video": ["A video", "Un vídeo"],
  "media.kindLabel.idea": ["Idea", "Idea"],
  "media.kindLabel.video": ["Video", "Vídeo"],
  "media.where": ["Where it is", "En qué punto está"],
  "media.status.backlog": ["Backlog — not started", "Pendiente — sin empezar"],
  "media.status.scripting": ["Scripting — writing the script", "Guion — escribiendo el guion"],
  "media.status.ready": ["Ready to record", "Listo para grabar"],
  "media.status.recording": ["Recording — filming", "Grabación — filmando"],
  "media.status.editing": ["Editing — putting it together", "Edición — montándolo"],
  "media.status.published": ["Published — already out", "Publicado — ya está fuera"],
  "media.planned": ["Planned date (optional)", "Fecha prevista (opcional)"],
  "media.save": ["Save to the list", "Guardar en la lista"],
  "media.backlog": ["Backlog", "Pendientes"],
  "media.backlogHint": ["Every idea and video you have saved, whatever stage it is in.", "Cada idea y vídeo que has guardado, en la fase que sea."],
  "media.empty": ["Nothing saved yet. Add a title above to start the list.", "Aún no hay nada. Añade un título arriba para empezar la lista."],
  "media.calendar": ["Calendar", "Calendario"],
  "media.calendarHint": ["Items with a planned date in the month you type, such as 2026-11.", "Elementos con fecha prevista en el mes que escribes, por ejemplo 2026-11."],
  "media.month": ["Month", "Mes"],
  "media.calendarEmpty": ["Nothing planned this month. Add a date above, or try another month.", "Nada previsto este mes. Añade una fecha arriba o prueba otro mes."],
  "media.metrics": ["Spreadsheet metrics", "Métricas de la hoja"],
  "media.metricsHint": ["Paste views, likes, comments, watch time, a date, and the video id from your own sheet. Leave a cell empty when you do not have that number. Keep the first line as video_id, metric_date, views, likes, comments, watch_minutes so the import can read it.", "Pega visualizaciones, me gusta, comentarios, tiempo de visionado, una fecha y el id del vídeo de tu propia hoja. Deja una celda vacía cuando no tengas ese número. Conserva la primera línea como video_id, metric_date, views, likes, comments, watch_minutes para que la importación pueda leerla."],
  "media.import": ["Import these numbers", "Importar estos números"],
  "media.lookup": ["Look up one video", "Consultar un vídeo"],
  "media.lookupHint": ["After you import a sheet, enter a video id from it to see the totals. Blank cells stay blank here too.", "Después de importar una hoja, escribe un id de vídeo de ella para ver los totales. Las celdas en blanco siguen en blanco aquí también."],
  "media.videoId": ["Video id from your sheet", "Id de vídeo de tu hoja"],
  "media.showTotals": ["Show totals", "Mostrar totales"],
  "media.metric.views": ["Views", "Visualizaciones"],
  "media.metric.likes": ["Likes", "Me gusta"],
  "media.metric.comments": ["Comments", "Comentarios"],
  "media.metric.watch_minutes": ["Watch time", "Tiempo de visionado"],
  "media.totals": ["Total entered: {total} · Left blank: {missing}", "Total introducido: {total} · En blanco: {missing}"],
  "media.noneYet": ["none yet", "aún ninguno"],

  "settings.lede": ["Local configuration. Secrets are stored in the SQLite database and are not shown again.", "Configuración local. Los secretos se guardan en la base SQLite y no se vuelven a mostrar."],
  "settings.loading": ["Loading settings…", "Cargando configuración…"],
  "settings.saved": ["Saved {key}.", "Guardado {key}."],
  "settings.language": ["Language", "Idioma"],
  "settings.languageHint": ["Interface language. Stored in this browser.", "Idioma de la interfaz. Se guarda en este navegador."],
  "settings.hardware": ["Hardware", "Hardware"],
  "settings.interval": ["Sample interval (seconds)", "Intervalo de muestra (segundos)"],
  "settings.temp": ["Temperature warning (C)", "Aviso de temperatura (C)"],
  "settings.ai": ["AI", "IA"],
  "settings.ollama": ["Ollama URL, blank uses the local default", "URL de Ollama; en blanco usa el valor local"],
  "settings.concurrent": ["Concurrent tasks", "Tareas simultáneas"],
  "settings.security": ["Security", "Seguridad"],
  "settings.nvdStored": ["An NVD API key is stored.", "Hay una clave de API de NVD guardada."],
  "settings.nvdMissing": ["No NVD API key stored. Searches still work with the public rate limit.", "No hay clave de API de NVD. Las búsquedas siguen funcionando con el límite público."],
  "settings.newKey": ["New API key", "Nueva clave de API"],
  "settings.saveKey": ["Save key", "Guardar clave"],
  "settings.clearKey": ["Clear key", "Borrar clave"],
  "settings.game": ["Game", "Juego"],
  "settings.maxServers": ["Maximum running servers", "Máximo de servidores en ejecución"],
} as const;

type MessageKey = keyof typeof messages;

function column(index: 0 | 1): Record<MessageKey, string> {
  const result = {} as Record<MessageKey, string>;
  for (const key of Object.keys(messages) as MessageKey[]) {
    result[key] = messages[key][index];
  }
  return result;
}

export const en: Record<MessageKey, string> = column(0);
export const es: Record<MessageKey, string> = column(1);

export type Translate = (key: string, vars?: Vars) => string;

function lookup(catalog: Record<string, string>, key: string): string | undefined {
  if (!Object.prototype.hasOwnProperty.call(catalog, key)) return undefined;
  const value = catalog[key];
  return typeof value === "string" ? value : undefined;
}

function interpolate(template: string, vars?: Vars): string {
  if (!vars) return template;
  return template.replace(/\{(\w+)\}/g, (match, name: string) => {
    const value = vars[name];
    return value === undefined ? match : String(value);
  });
}

function catalogFor(language: Language): Record<string, string> | undefined {
  switch (language) {
    case "en":
      return undefined;
    case "es":
      return es;
    default: {
      const unreachable: never = language;
      return unreachable;
    }
  }
}

export function translate(language: Language, key: string, vars?: Vars): string {
  const localized = catalogFor(language);
  const template = (localized ? lookup(localized, key) : undefined) ?? lookup(en, key) ?? key;
  return interpolate(template, vars);
}

export function phrase(t: Translate, key: string, fallback: string): string {
  const label = t(key);
  return label === key ? fallback : label;
}

function readLanguage(): Language {
  try {
    const stored = localStorage.getItem(LANGUAGE_STORAGE_KEY);
    if (stored === "en" || stored === "es") return stored;
  } catch {
    // Storage can be blocked. English remains the default.
  }
  return "en";
}

let activeLanguage: Language = readLanguage();

if (typeof document !== "undefined") {
  document.documentElement.lang = activeLanguage;
}

function remember(next: Language) {
  activeLanguage = next;
  try {
    localStorage.setItem(LANGUAGE_STORAGE_KEY, next);
  } catch {
    // The choice still applies until the page is closed.
  }
  if (typeof document !== "undefined") document.documentElement.lang = next;
}

export function copy(key: string, vars?: Vars): string {
  return translate(activeLanguage, key, vars);
}

interface I18nValue {
  language: Language;
  setLanguage: (language: Language) => void;
  t: Translate;
}

const I18nContext = createContext<I18nValue | null>(null);

export function LanguageProvider({ children }: { children: ReactNode }) {
  const [language, setLanguageState] = useState<Language>(activeLanguage);

  const setLanguage = useCallback((next: Language) => {
    remember(next);
    setLanguageState(next);
  }, []);

  const value = useMemo<I18nValue>(
    () => ({
      language,
      setLanguage,
      t: (key, vars) => translate(language, key, vars),
    }),
    [language, setLanguage],
  );

  return createElement(I18nContext.Provider, { value }, children);
}

export function useI18n(): I18nValue {
  const value = useContext(I18nContext);
  if (value) return value;
  return {
    language: activeLanguage,
    setLanguage: remember,
    t: (key, vars) => translate(activeLanguage, key, vars),
  };
}
