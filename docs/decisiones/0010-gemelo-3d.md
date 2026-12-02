# ADR-0010: Gemelo del cobot en 3D

- Estado: **Aceptada** (usuario, 2026-12-02). **Rev. 2026-12-02:** se dibuja con **z-buffer** (numpy) en vez del orden del pintor. Reemplaza la alternativa «gemelo en 3D», descartada en la ADR-0009.
- Relacionadas: [ADR-0009](0009-vistas-tematicas-y-gemelo-del-cobot.md), [ADR-0005](0005-modo-brazo-teaching.md) rev. 2

## Contexto
- La v1.9 dibuja el gemelo en dos vistas 2D: una lateral y una superior.
- El usuario pidió un gemelo **3D** (2026-12-02). Además, con el control del brazo (ADR-0005 rev. 2) hace falta ver
  el fantasma del cursor y el brazo real en el espacio, no solo proyectados.
- La ADR-0009 descartó el 3D por el costo de OpenGL en la Deck. Pero la escena es pequeña: el cuerpo
  del AMR (4 cajas), el LiDAR, 4 tramos, 4 articulaciones, la pinza y el fantasma. Son unas 150 caras como mucho.
- La cinemática de `cobot.py` ya da (x, y, z) en `base_link` de cada articulación (`a_robot`).

## Decisión propuesta
- **Motor:** 3D **por software con pygame**, sin OpenGL ni dependencias nuevas.
  - Proyección en perspectiva con una cámara orbital.
  - Caras planas con sombreado simple (según la normal).
  - **Orden del pintor por pieza** (rev. 2026-12-02): cada pieza es convexa (caja, cilindro, esfera o un trozo de
    tramo de ≤ 12 cm). De cada pieza se pintan solo las caras que miran a la cámara.
  - **Cómo se ordenan las piezas:**
    - Solo importan las parejas cuyas **siluetas se superponen en pantalla** (polígonos convexos, prueba de ejes separadores).
    - Para esas parejas, si sus cajas se separan en x, y o z, va delante la que queda del lado del ojo (exacto para
      piezas convexas).
    - Si las cajas se traslapan, se busca un **plano de alguna cara** que deje a la otra pieza afuera; también es exacto.
      Solo cuando dos piezas se cruzan de verdad (el tubo que entra en la carcasa del motor) decide la distancia al ojo.
    - Se probaron 3240 combinaciones de vista y pose sin un solo ciclo.
  - **Por qué no basta algo más simple:** ordenar cara por cara dejaba ver aristas de abajo. Ordenar por la distancia
    al centro de cada pieza tapaba una rueda con el chasis, y la caja de MDF tapaba el pedestal del brazo
    (capturas reales en la Deck, 2026-12-02).
  - Grises sobre negro para cuidar el OLED.
- **Qué se dibuja** (modelo visual hecho con **fotos del AMR**, 2026-12-02; la geometría de choques sigue en
  `cobot.CUERPO`):
  - el piso, como una rejilla tenue de 10 cm;
  - el **chasis de aluminio, sólido** (también donde se monta la base del brazo), y la **caja de MDF** al frente;
  - el **LiDAR negro** sobre su base, en la posición del URDF (pedido del usuario: antes iba en azul);
  - en el borde izquierdo de la caja: el **paro de emergencia** (rojo sobre amarillo) atrás, junto al brazo, y hacia el
    frente, en fila, los **tres fusibles** y el **botón azul** iluminado, como en las fotos;
  - el **pedestal negro facetado** bajo el brazo;
  - las **ruedas mecanum**: disco negro con rodillos **blancos** en la delantera izquierda y la trasera derecha, y
    **negros** en la delantera derecha y la trasera izquierda, como en el AMR real;
  - entre q1 y q2: un **cuerpo blanco que gira** sobre el pedestal y que, en la misma pieza, sube vertical sobre el
    eje de q1 hasta el motor del hombro. No es un tramo diagonal;
  - **los tubos van lado a lado**, no en un mismo plano (foto de arriba del usuario):
    - cada tubo sale de la abrazadera, a un lado de la carcasa, y entra al bloque blanco bajo la carcasa siguiente;
    - los planos se reparten a partir de la pinza, que queda en el plano de la cinemática del equipo (el TCP no se
      mueve), hacia adentro, y el hombro queda sobre el eje de q1;
    - el hombro tiene negra la mitad del lado de la abrazadera;
    - una prueba revisa que ningún tubo atraviese una carcasa;
  - en cada junta, el **motor** en una carcasa blanca, con el disco negro del motor en las caras y orientado con el
    eje de la junta;
  - **hombro y codo (q2, q3)**, como en las fotos del motor 3:
    - a la salida, una **placa negra hexagonal** en la cara del motor y una **funda negra cuadrada** que sujeta el tubo;
    - el tubo de q2 no apunta al centro del codo: va **13.091° bajo la recta hombro-codo** (el ángulo fijo de la DH
      del equipo) y entra por abajo en una **«bota» blanca** que sube hasta el motor (a2·sen 13.09° ≈ 9.5 cm, igual
      que la bota real);
  - **muñeca (q4)**: se queda como la aprobó el usuario. El antebrazo llega recto a un bloque blanco bajo la
    carcasa, y una abrazadera negra hexagonal sujeta la pinza. Hubo un cambio por error que se deshizo;
  - las juntas siguen donde dice la cinemática;
  - los **tubos de aluminio** entre esas piezas y la **pinza negra con la cámara** apoyada encima;
  - ninguna pieza flota: una prueba revisa que cada pieza del brazo toque a otra. El cable en espiral no se dibuja.
  - el AMR: chasis, segundo piso, pedestal y ruedas;
  - la pinza abierta o cerrada.
  - Un tramo a menos de 5 cm del cuerpo se pinta en ámbar, como ahora.
  - En modo BRAZO también se dibuja el **fantasma** del cursor, en verde o rojo y en contorno.
- **Cámara:**
  - **Orbitar:** arrastrando con el dedo sobre el gemelo (giro y elevación). La elevación va de 2° a 89°: la cámara
    nunca baja del piso.
  - **Acercar:** pellizcando o con los botones **+** y **-**. La escala ya no se multiplica por la distancia de la
    cámara; antes se anulaba y el zoom solo cambiaba la perspectiva (reporte del usuario, 2026-12-02).
  - **Vistas fijas:** tres botones táctiles: **ISO** (por defecto), **Lado** y **Arriba**. Las dos últimas reemplazan las vistas 2D actuales.
  - Los sticks no mueven la cámara, porque siguen manejando la base o el cursor.
- **Vistas de la app:**
  - **Cobot:** el gemelo 3D ocupa el espacio de los dos 2D actuales.
  - **General:** una miniatura con la vista ISO fija.
- **Rendimiento:** la escena proyectada se guarda y solo se recalcula si cambian el brazo (≤ 5 Hz), la pinza o la
  cámara. Recalcular cuesta ~20 ms en la Deck con el modelo detallado; un cuadro sin cambios tarda 2.7 ms en
  dibujar la vista Cobot completa. Medido con la app en vivo corriendo a la vez; cabe en el ciclo de 50 ms (20 Hz).
- **Sin cambios en el ICD:** usa los mismos `cobot_joints` (ROS-18). Solo cambia la Deck.

## Revisión: z-buffer (2026-12-02)
- **Problema:** con el orden del pintor, aun ordenando por pieza y con planos separadores, algunas piezas se dibujaban
  encima de otras al girar la cámara. Es un límite del método, no un error suelto: donde dos piezas se cruzan (el
  tubo que entra en la carcasa del motor, la abrazadera dentro de ella) no existe un orden correcto.
- **Decisión** (del usuario, entre numpy, OpenGL y un BSP en Python puro): **z-buffer por software con numpy**.
  - `gemelo3d.rasterizar` pinta cada cara convexa en una sola pasada y guarda, por píxel, la profundidad (1/z,
    lineal en pantalla). Solo queda lo más cercano, así que el resultado no depende del orden de las piezas (hay
    pruebas que mezclan el orden y comparan las imágenes).
  - Se calcula **en un hilo aparte**, con **supermuestreo a 1.5×** del área, y se reduce con suavizado (menos
    aliasing). El ciclo de control (deadman, `cobot_hold`) nunca espera al dibujo, y la pantalla muestra la
    última imagen terminada.
  - Se vuelve a calcular solo si cambian el brazo, la pinza, la frescura de los datos o la cámara.
  - **Medido en la Deck:** 33 ms por imagen en el hilo (1.5×); el ciclo dibuja la vista Cobot en 1.9 ms.
- **Dependencia nueva:** numpy (2.5.5 en `~/deck-teleop-venv`, declarado en `deck/pyproject.toml`). Si falta,
  la app sigue funcionando con el orden del pintor.
- **Descartados:** OpenGL (más dependencias y un contexto GL que no se mezcla bien con la pantalla 2D de pygame)
  y un árbol BSP en Python puro (lento al mover el brazo y mucho más código).

## Alternativas descartadas
- **OpenGL (`moderngl`/`PyOpenGL`):** suma dependencias al venv de la Deck y obliga a mezclar el contexto GL
  con la UI de pygame. No hace falta con tan pocas caras.
- **Mantener 2D y agregar una tercera vista:** el usuario pidió 3D.

## Consecuencias
- (+) Se ve la postura real del brazo respecto al LiDAR desde cualquier ángulo, junto con el fantasma antes de moverlo.
- (−) Código nuevo de proyección y orden de caras, que se prueba con pruebas puras (proyección de puntos
  conocidos) y con capturas en la Deck.
- (−) El orden del pintor puede fallar con caras que se cruzan. Se acepta, porque es solo un aviso visual.
