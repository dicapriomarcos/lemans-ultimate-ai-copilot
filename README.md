# 🏎️ LMU AI Race Engineer — Copiloto en Tiempo Real con IA

Ingeniero de pista en tiempo real para **Le Mans Ultimate (LMU)** que lee tu telemetría en vivo y te habla por radio con **mensajes dinámicos generados por IA** (nunca frases estáticas pregrabadas), con **voz neuronal gratuita en español**, **efecto de radio de boxes** y **Push-to-Talk** (teclado o botón del volante).

---

## ✨ Qué hace
- **Telemetría en vivo de LMU**:
  - **Shared Memory** (`$rFactor2SMMP_Telemetry$` / `$rFactor2SMMP_Scoring$`): temperaturas y desgaste de los 4 neumáticos, frenos, gaps delante/detrás, posición general y en clase, banderas amarillas por sector, bandera azul multiclase, daños, lluvia, combustible y vueltas.
  - **API REST local de LMU** (`http://localhost:6397`): **Energía Virtual (%)** y consumo por vuelta para calcular tu ventana de parada exacta.
- **Avisos proactivos inteligentes (sin spam)**: detecta sobrecalentamiento de gomas/frenos, pinchazos, banderas amarillas, tráfico multiclase, rivales acercándose, lluvia, vueltas rápidas y ventana de boxes por Energía Virtual/combustible.
- **Push-to-Talk multimodal**: mantén pulsada una tecla (por defecto `V`) o un botón de tu volante y pregúntale lo que quieras (*"¿cuántas vueltas me quedan de energía?"*, *"¿cómo están las gomas delanteras?"*, *"¿a cuánto está el de detrás?"*).
- **100% Gratuito**: usa **Gemini API Free Tier** (`gemini-3.5-flash-lite`) + **Edge TTS** (voces neuronales gratuitas). También soporta **Ollama** si quieres 100% offline.

---

## 🚀 Puesta en marcha rápida (2 minutos)

### 1. Consigue tu clave gratuita de Gemini API
1. Entra en [Google AI Studio (API Keys)](https://aistudio.google.com/apikey) con tu cuenta de Google.
2. Pulsa **Create API Key** (no requiere tarjeta de crédito; la capa gratuita sobra para correr).
3. Copia `.env.example` como `.env` y pega tu clave en `GEMINI_API_KEY=...`.

### 2. Prueba el audio y el modo simulación (sin abrir LMU)
Desde PowerShell en esta carpeta:

```powershell
# Probar voz y efecto de radio
.\.venv\Scripts\python.exe main.py --test-radio

# Probar el ingeniero en una carrera simulada en Le Mans (Hypercar)
.\.venv\Scripts\python.exe main.py --demo
```

En el modo `--demo` verás la telemetría en vivo, escucharás al ingeniero reaccionar a eventos dinámicos y podrás mantener pulsada la tecla **`V`** para hacerle preguntas por micrófono.

---

## 🎮 Conectar con Le Mans Ultimate (LMU)

Para que LMU exponga su telemetría en Shared Memory (igual que SimHub, TinyPedal o CrewChief):

1. Descarga `rFactor2SharedMemoryMapPlugin_x64.dll` (el plugin estándar de TheIronWolfModding usado por TinyPedal / SimHub).
2. Cópialo en:
   `<Carpeta de Steam>\steamapps\common\Le Mans Ultimate\Plugins\rFactor2SharedMemoryMapPlugin_x64.dll`
3. Abre `<Carpeta de LMU>\UserData\player\CustomPluginVariables.JSON` y asegúrate de tener esta entrada:
   ```json
   "rFactor2SharedMemoryMapPlugin64.dll": {
     " Enabled": 1,
     "DebugISIInternals": 0,
     "DebugOutputLevel": 0,
     "DebugOutputSource": 1,
     "DedicatedServerMapGlobally": 0,
     "EnableDirectMemoryAccess": 0,
     "EnableHWControlInput": 1,
     "EnableRulesInput": 0,
     "EnableWeatherInput": 0,
     "UnsubscribedBuffersMask": 160
   }
   ```
   *(Nota: si ya usas SimHub, TinyPedal o CrewChief en LMU, esto probablemente ya está activado).*
4. Ejecuta el copiloto antes o durante tu sesión:
   ```powershell
   .\.venv\Scripts\python.exe main.py
   ```

---

## 🎛️ Configurar Push-to-Talk en el Volante y cambiar voz

```powershell
# Ver tus volantes/joysticks y micrófonos
.\.venv\Scripts\python.exe main.py --list-devices

# Ver todas las voces gratuitas en español
.\.venv\Scripts\python.exe main.py --list-voices
```

Luego edita `.env`:
- `PTT_KEY=v` (tecla de teclado)
- `PTT_JOYSTICK_INDEX=0` y `PTT_JOYSTICK_BUTTON=3` (botón de tu volante)
- `TTS_VOICE=es-ES-AlvaroNeural` (o `es-MX-JorgeNeural`, `es-AR-TomasNeural`, `es-ES-ElviraNeural`)
- `ENGINEER_STYLE=wec_pro` (o `motivador` / `acido`)
