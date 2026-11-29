# agent-orchestrator: guía de uso

`agent-orchestrator` es un plugin que fija una sola forma de trabajar con agentes. El chat que abres a mano se convierte en el **Orquestador**: trabaja siempre por issue, reparte las tareas a workers, da a cada worker un revisor independiente y, al terminar, deja un PR listo para que tú lo integres, con las métricas reales de lo que costó. Lo instalas una vez y cada chat nuevo ya sabe trabajar así, sin volver a explicarle el método.

## Importante: es un plugin, no una skill de skills.sh

Este plugin **no se instala con skills.sh** (ni con la CLI `skills`). skills.sh solo copia archivos de una carpeta y no puede activar hooks ni extensiones; sin ellos el Orquestador nunca arranca y no hay nada que bloquee un push a `main`. Si lo instalas así, parecerá que se instaló y no funcionará. Usa los comandos de cada herramienta que están más abajo.

## Qué hace

- Platicar, preguntar o diseñar una idea no necesita issue. En cuanto hay que **ejecutar** algo (cambiar código, archivos o configuración), el Orquestador pide un issue existente o lo crea con `gh issue create`, con su rama propia. **Nunca se trabaja en `main`.**
- Al final del diseño recomienda un flujo según la complejidad y explica por qué; tú lo confirmas o eliges otro.
- Ejecuta el flujo: subissues, un worker por subissue, su revisor independiente (ningún agente se revisa a sí mismo), y pruebas y documentación si el proyecto las tiene. **Máximo 5 agentes a la vez**, y solo en paralelo lo que es independiente.
- Al terminar sube **solo la rama del issue**, abre el PR que enlaza el issue («Closes #N»), publica las métricas en el issue y te avisa: «listo para integrar». **Integrar es siempre tuyo: el Orquestador nunca fusiona.**
- Ningún commit ni PR lleva atribución a IA.

## Qué no hace

- No integra ni sube a `main`, aunque se lo pidan o lo intente (ver «Protección contra push a main»).
- No trabaja sin issue cuando hay que ejecutar algo.
- No convierte en Orquestador a los workers: llevan la marca `AGENT_ORCHESTRATOR_ROLE=worker`.
- No inventa métricas: donde no hay dato escribe «sin datos», «sin precio» o «no verificado».
- Solo cubre macOS (Linux sin probar; Windows fuera de alcance) y las cinco herramientas de abajo.

## Requisitos

Antes de la primera tarea el Orquestador comprueba cada requisito (`check`) y, si falta alguno, dice cuál y cómo resolverlo. Versiones: las probadas el 2026-11-29 en macOS; las anteriores no están probadas.

| Requisito | Para qué | Versión probada | Obligatorio |
|---|---|---|---|
| Git | Ramas y copias de trabajo por subissue (`git worktree`) | 2.52.0 | Sí |
| GitHub CLI (`gh`) con sesión iniciada | Crear el issue y sus subissues, ligar la rama al issue, abrir el PR y publicar las métricas | 2.98.0 | Sí |
| Permiso `repo` del token de `gh` | Issues, ramas y PR | — | Sí |
| Repo con remoto en GitHub y permiso de escritura | Subir la rama del issue y abrir el PR | — | Sí |
| Python 3 | Scripts del plugin (solo biblioteca estándar; incluye `sqlite3` para leer OpenCode) | 3.9 o superior (probado con 3.14) | Sí |
| Al menos una herramienta instalada y con sesión, para ser el Orquestador | Ser el chat Orquestador | Claude Code 2.1.332, Codex 0.172.0, OpenCode 2.0.10, pi 1.5.0, Antigravity 1.5.18 | Sí, una |
| Cada herramienta que uses como worker, instalada y con sesión | Lanzar workers con ella | Las mismas | Solo las que use el flujo |
| OpenCode con API de plugins v2 | El plugin usa `ctx.session.hook` | 2.x | Solo para OpenCode |
| Aprobar los hooks en Codex (una vez por versión del plugin) | Codex no ejecuta hooks sin aprobar | — | Solo para Codex |

## Instalación

Las cinco instalaciones se **verificaron el 2026-11-29 desde una ruta local** (una copia del repo en la misma máquina). Lo que falta es probarlas **desde GitHub**: ese paso está marcado como «pendiente de verificar en la aceptación, T12» en cada herramienta.

### Claude Code y Codex (desde el marketplace de GitHub de este repo)

Claude Code:

```bash
claude plugin marketplace add CodeLab614-AI/skills
claude plugin install agent-orchestrator@codelab614-skills
```

Verificado desde ruta local el 2026-11-29; desde GitHub: pendiente de verificar en la aceptación, T12. La instalación es de alcance usuario por defecto y no pide aprobación.

Codex:

```bash
codex plugin marketplace add CodeLab614-AI/skills
codex plugin add agent-orchestrator@codelab614-skills
```

Verificado desde ruta local el 2026-11-29; desde GitHub: pendiente de verificar en la aceptación, T12. Después abre Codex: verás «Hooks need review» (el plugin trae 2 hooks). Entra a esa pantalla y pulsa `t` (confiar en todos). Cada hook muestra un mensaje que empieza con `agent-orchestrator:`, así sabes cuáles son. Sin esa aprobación Codex **no ejecuta** los hooks (ni siquiera `codex exec` lo avisa). **Codex vuelve a pedir la aprobación después de cada actualización del plugin.**

### OpenCode, pi y Antigravity (clonando el repo una vez)

Estas tres herramientas no tienen un marketplace que sirva para este plugin. Clona el repo una sola vez en una carpeta fija (si ya existe `~/.agent-orchestrator/src`, no lo clones otra vez: usa `git -C ~/.agent-orchestrator/src pull`):

```bash
git clone https://github.com/CodeLab614-AI/skills ~/.agent-orchestrator/src
```

Y luego, según la herramienta (los tres comandos se verificaron desde ruta local el 2026-11-29; el clon desde GitHub: pendiente de verificar en la aceptación, T12):

- **OpenCode**: un enlace simbólico (symlink) al archivo único del plugin dentro de la carpeta de plugins de OpenCode.

  ```bash
  mkdir -p ~/.config/opencode/plugins
  ln -sfn ~/.agent-orchestrator/src/plugins/agent-orchestrator/opencode/agent-orchestrator.js ~/.config/opencode/plugins/agent-orchestrator.js
  ```

  `ln -sfn` reemplaza el enlace si ya existía, así que se puede repetir. Es la única forma que funciona en OpenCode 2.0.10: `opencode plugin add` con una subcarpeta del repo falla (npm busca el `package.json` en la raíz), una carpeta local en `opencode.json` se ignora sin avisar, y OpenCode solo carga archivos sueltos de `~/.config/opencode/plugins/`, no carpetas.
- **pi**:

  ```bash
  pi install ~/.agent-orchestrator/src/plugins/agent-orchestrator
  ```
- **Antigravity**:

  ```bash
  agy plugin install ~/.agent-orchestrator/src/plugins/agent-orchestrator
  ```

  Copia la carpeta a `~/.gemini/config/plugins/agent-orchestrator/`.

### Actualizar

- Claude Code y Codex: actualiza desde el marketplace con el comando de plugins de cada herramienta. En Codex, aprueba los hooks otra vez.
- OpenCode y pi: `git -C ~/.agent-orchestrator/src pull` (el symlink de OpenCode y la instalación de pi apuntan a esa carpeta).
- Antigravity: `git -C ~/.agent-orchestrator/src pull` y vuelve a ejecutar `agy plugin install ~/.agent-orchestrator/src/plugins/agent-orchestrator`, porque ese comando **copia** la carpeta.

## Desinstalación

| Herramienta | Comando | Qué queda después |
|---|---|---|
| Claude Code | `claude plugin uninstall agent-orchestrator@codelab614-skills` y `claude plugin marketplace remove codelab614-skills` | Nada |
| Codex | `codex plugin remove agent-orchestrator@codelab614-skills` y `codex plugin marketplace remove codelab614-skills` | Quedan las aprobaciones de hooks (secciones `[hooks.state."agent-orchestrator@codelab614-skills:…"]` en `~/.codex/config.toml`) y la carpeta `~/.codex/plugins/cache/codelab614-skills/`: bórralas a mano |
| OpenCode | Borra el archivo `~/.config/opencode/plugins/agent-orchestrator.js` (el symlink) | Nada |
| pi | `pi remove ~/.agent-orchestrator/src/plugins/agent-orchestrator` | Nada |
| Antigravity | `agy plugin uninstall agent-orchestrator` | Quedan vacíos `~/.gemini/antigravity-cli/plugin_data/agent-orchestrator/` y `~/.gemini/config/import_manifest.json`: bórralos si quieres |

Si ya no usarás OpenCode, pi ni Antigravity, puedes borrar `~/.agent-orchestrator/src`. Ojo: eso **no borra el estado** del plugin, que vive aparte.

### Restos de estado y de proyecto

| Dónde | Qué es | Cómo quitarlo |
|---|---|---|
| `~/.agent-orchestrator/` (`sessions/`, `errors.log`, `src/`) | Sesiones del Orquestador, registro de errores y el clon | Borra la carpeta entera; si solo borras `src`, `sessions/` y `errors.log` se quedan |
| `<.git>/agent-orchestrator` de cada repo donde lo usaste | Estado por repo: `runs/` (registro de cada lanzamiento de worker), `slots/` (cupos del máximo de 5), `issues/<N>.json` (ventana de tiempo y subissues hechas) e `issues/<N>.live-metrics.md` (cuerpo del comentario de métricas en vivo) | Corre `git rev-parse --git-common-dir` desde el repo (si sale una ruta relativa, resuélvela desde la raíz del repo) y borra `<resultado>/agent-orchestrator`. Usa justo ese comando: otros que parecen equivalentes apuntan, dentro de un worktree, a una carpeta que el plugin no usa |
| `.agents/agents/` y `.agents/workflows/` | Roles y flujos que copió `init`; **son del proyecto** y quizá los editaste | Bórralos solo si quieres; si no, déjalos |

### Quitar el hook de git que instaló `init`

`init` instala en cada proyecto un hook `pre-push` de git que rechaza cualquier push a `main` (segunda capa de protección). Desinstalar el plugin **no lo quita**. Para quitarlo, en el proyecto:

1. Busca la carpeta de hooks: `git rev-parse --git-path hooks` (respeta `core.hooksPath`).
2. Borra el archivo `pre-push` de esa carpeta.
3. Si existe `pre-push.agent-orchestrator-chained`, es tu hook anterior, que `init` renombró y llamaba después del suyo: devuélvele su nombre (`mv pre-push.agent-orchestrator-chained pre-push`).

## Qué puede y qué no puede cada herramienta

Probado en vivo el 2026-11-29: las cinco recibieron el contexto como Orquestador, los workers no, y el hook bloqueó el comando de push a `main`.

| Herramienta | Nombre «Orquestador» en la pestaña | Aprobación | Costo en las métricas | Razonamiento |
|---|---|---|---|---|
| Claude Code | Sí | Ninguna | Calculado | Va dentro de la salida |
| Codex | No | Una vez por versión del plugin (hooks) | Calculado | Va dentro de la salida |
| OpenCode | Sí | Ninguna | Lo reporta la herramienta | Se reporta aparte |
| pi | Sí | Ninguna | Lo reporta la herramienta | Va dentro de la salida |
| Antigravity | No (solo `/rename` a mano) | Ninguna (instalación global) | Calculado | No verificado |

Notas: en Antigravity el hook de arranque también se dispara en los workers, por eso la marca de worker es imprescindible; lo verificado (una prueba anterior con agy 1.5.1 (2026-11-06)) es que en modo `--print` una lectura fuera de la carpeta del repo se deniega y corta la sesión; la escritura fuera del worktree es no verificada (ver `plugins/agent-orchestrator/workers/NOTES.txt`). En pi, como worker hace falta la extensión de permisos que trae el plugin.

## Cómo funcionan las métricas

- El Orquestador mantiene **un comentario en vivo en el issue**, que se actualiza tras cada subissue que se une, con el estado hasta ese momento; al terminar queda el comentario final. Nada se calcula de memoria: sale de los registros que cada herramienta guarda en tu máquina.
- Por cada agente y tarea: herramienta, modelo, tiempo de trabajo, tokens de entrada y salida, caché leída y escrita, razonamiento, costo y vueltas de revisión, más los totales del issue.
- **Solo cuenta el tiempo de trabajo real**: desde que el agente recibe una orden hasta que entrega. Las esperas a ti (de un día para otro, por ejemplo) no cuentan. Hay dos totales: lo que trabajó cada agente y el tiempo de reloj del issue (sin sumar dos veces el trabajo en paralelo).
- **Costo**: OpenCode y pi lo guardan y se usa tal cual. Claude Code, Codex y Antigravity solo guardan tokens; el costo se calcula con una tabla de precios con fecha dentro del plugin y se rotula «calculado» (con suscripción, equivale a precio de API).
- El Orquestador también cuenta: marca cuándo empieza y termina cada issue, así un mismo chat puede llevar varios issues sin mezclar números.
- Los subagentes que el Orquestador lanza dentro de su propia sesión se leen solo en Claude Code; en las otras cuatro herramientas aparecen como «no verificado» y no suman filas.

## Cómo agregar un flujo

Los flujos son archivos Markdown en `.agents/workflows/` de tu proyecto (`init` copia ahí `agent-flow-quick.md` y `agent-flow-full.md` sin sobrescribir lo que ya tengas). Para crear uno nuevo:

1. Copia uno existente a un archivo nuevo con prefijo `agent-flow-`, por ejemplo `.agents/workflows/agent-flow-docs.md`.
2. Edita la tabla de pasos: cada fila dice qué rol usa (un archivo `agent-*.md` de `.agents/agents/`), con qué herramienta, modelo y esfuerzo.
3. Escribe el orden: qué se hace primero, qué pasa si el revisor responde `NO PASA` (vuelve al worker con el informe) y cuándo se avisa.

Al terminar el diseño, el Orquestador te recomendará el flujo que mejor encaje, incluido el tuyo. Los roles (`agent-code-worker.md`, `agent-code-reviewer.md`, y los de pruebas unitarias, E2E y documentación) también son archivos que puedes editar.

## Protección contra push a main (dos capas)

1. **Capa 1, el hook de la herramienta.** Antes de ejecutar cada comando de shell, un hook lee el comando y lo rechaza si es un push a `main` o a la rama principal del remoto, o una integración a ella (`git merge` estando en `main`, `gh pr merge`, `gh api` que fusione). Entiende comillas, `$(...)`, `bash -c`, `eval` y envoltorios como `sudo` o `xargs`. Unir ramas auxiliares a la rama del issue en local sí está permitido.
2. **Capa 2, el hook `pre-push` de git** que instala `init`. Rechaza cualquier push cuyo destino sea `refs/heads/main`, sin importar qué lo lanzó (un script, un Makefile, una variable de shell). Si ya tenías un `pre-push`, lo encadena en lugar de reemplazarlo.

La rama protegida es `main`, `master` y la rama a la que apunta `origin/HEAD`.

## Regla para la IA

Vigente desde el 2026-11-29: **la IA solo sube la rama de su issue y abre el PR; nunca sube a `main` ni integra; la persona integra.** El Orquestador hace `push` únicamente de la rama del issue, abre el PR con «Closes #N» y te avisa; fusionar es siempre cosa tuya.

## Más detalle técnico

Los hechos verificados de empaquetado (manifiestos, hooks, qué salida entiende cada herramienta) están en [plugins/agent-orchestrator/PACKAGING.md](../plugins/agent-orchestrator/PACKAGING.md).
