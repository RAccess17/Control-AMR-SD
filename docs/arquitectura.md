# Arquitectura

## Contexto del sistema

```mermaid
flowchart LR
    subgraph Deck[Steam Deck - SteamOS]
        T[deck-teleop]
    end
    B[(Broker MQTT)]
    subgraph NUC[NUC - ROS 2]
        BR[Puente MQTT→ROS 2] --> MUX[twist_mux] --> CTRL[Controlador base]
        NAV[Nav2] --> MUX
    end
    T -- cmd_vel / estop / status --> B --> BR
    CTRL --> AMR[AMR]
```

La Deck **no** corre ROS 2: solo habla MQTT. Así la Deck no depende de la
distribución de ROS, de DDS ni de que esté en la misma red DDS que la NUC.

## Capas internas de `deck-teleop`

```mermaid
flowchart LR
    IN[input<br/>GamepadSource] -->|GamepadState| CORE
    subgraph CORE[controller - lógica pura]
        S[safety<br/>deadman / e-stop] --> M[mapping<br/>zona muerta, expo, escala]
        M --> R[SlewRateLimiter<br/>límite de aceleración]
    end
    CORE -->|OutgoingMessage| P[protocol<br/>JSON v1] --> TX[transport<br/>MQTT / consola]
```

| Módulo | Responsabilidad | Depende de hardware/red |
|---|---|---|
| `models` | Tipos de datos (`GamepadState`, `VelocityCommand`) | No |
| `config` | Cargar y validar el TOML | No |
| `input` | Leer el mando y traducir índices crudos a nombres lógicos | Sí (pygame) |
| `mapping` | Ejes → velocidades | No |
| `safety` | Deadman, e-stop con enclavamiento, desconexión | No |
| `controller` | Orquestar un *tick*: estado → mensajes | No |
| `protocol` | Topics y serialización | No |
| `transport` | Publicar (MQTT o consola) | Sí (red) |
| `app` | CLI, lazo a frecuencia fija, cableado | — |

**Regla:** todo lo que es lógica de decisión vive en módulos sin E/S, para
probarlo con pytest sin mando ni broker. El hardware y la red quedan en
los bordes, detrás de interfaces (`GamepadSource`, `Publisher`).

## Máquina de estados de seguridad

```mermaid
stateDiagram-v2
    [*] --> NO_DEADMAN
    NO_DEADMAN --> OK: deadman presionado
    OK --> NO_DEADMAN: deadman suelto
    OK --> DISCONNECTED: mando perdido
    NO_DEADMAN --> DISCONNECTED: mando perdido
    DISCONNECTED --> NO_DEADMAN: mando reconectado
    OK --> ESTOP: botón e-stop
    NO_DEADMAN --> ESTOP: botón e-stop
    ESTOP --> NO_DEADMAN: reset presionado y e-stop y deadman sueltos
```

`ESTOP` queda enclavado: soltar el botón no lo libera, solo el botón de reset.

## Estructura del repositorio (propuesta)

Un solo repositorio con los dos extremos, porque los dos implementan el mismo
contrato y conviene versionarlos juntos:

```
Control Steam Deck/
├── docs/                 requisitos, ICD, arquitectura, ADRs, plan
├── deck/                 app de la Steam Deck (Python, pyproject, tests/)
├── nuc_bridge/           paquete ROS 2 (ament_python): MQTT → /cmd_vel + watchdog
├── tools/                scripts de apoyo (broker de prueba, grabación de mensajes)
└── CHANGELOG.md
```

## Decisiones
Ver [`decisiones/`](decisiones/) (ADRs).
