package de.monaco85.golf

import de.monaco85.golf.vision.ClubMeasurement
import de.monaco85.golf.vision.DetectorConfig
import de.monaco85.golf.vision.DetectorState
import de.monaco85.golf.vision.RejectReason
import de.monaco85.golf.vision.ShotDetector
import de.monaco85.golf.vision.ShotDetectorListener
import de.monaco85.golf.vision.Vec2
import kotlin.math.abs
import kotlin.test.Test
import kotlin.test.assertEquals
import kotlin.test.assertNotNull
import kotlin.test.assertTrue

class VisionPipelineTest {

    private class Recorder : ShotDetectorListener {
        val shots = ArrayList<ClubMeasurement>()
        val rejects = ArrayList<RejectReason>()
        val states = ArrayList<DetectorState>()
        override fun onShot(measurement: ClubMeasurement) { shots += measurement }
        override fun onRejected(reason: RejectReason) { rejects += reason }
        override fun onStateChanged(old: DetectorState, new: DetectorState) { states += new }
    }

    /**
     * Spielt eine komplette Szene ab: Ball liegt, Schläger kommt, Ball verschwindet nach dem Treffer.
     * @param phase Bruchteil einer Bildperiode, um den der Treffer nach einem Bild liegt (0..1)
     */
    private fun run(
        scene: SyntheticScene,
        swing: (impactT: Double) -> SyntheticScene.Swing,
        ballPx: Vec2,
        fps: Double = 240.0,
        phase: Double = 0.5,
        ballGoneAfterImpact: Boolean = true,
        manualBall: Boolean = false,
        frames: Int = 100,
        rightHanded: Boolean = true,
    ): Recorder {
        val rec = Recorder()
        val detector = ShotDetector(scene.width, scene.height, scene.calibration, DetectorConfig(), rec)
        detector.setRightHanded(rightHanded)
        if (manualBall) detector.setManualBallPosition(ballPx)
        val ballWorld = scene.calibration.toWorld(ballPx)
        val dt = 1.0 / fps
        val impactT = (24 + phase) * dt
        val s = swing(impactT)
        for (k in 0 until frames) {
            val t = k * dt
            val ballVisible = !(ballGoneAfterImpact && t >= impactT)
            detector.process(scene.render(t, if (ballVisible) ballPx else null, if (k >= 12) s else null, ballWorld))
        }
        return rec
    }

    private fun assertMeasurement(m: ClubMeasurement, speedMps: Double, path: Double, face: Double, offset: Double) {
        assertTrue(abs(m.speedMps - speedMps) / speedMps < 0.01, "Speed ${m.speedMps} vs $speedMps")
        assertTrue(abs(m.pathDeg - path) < 0.5, "Pfad ${m.pathDeg} vs $path")
        assertTrue(abs(m.faceAngleDeg - face) < 0.5, "Face ${m.faceAngleDeg} vs $face")
        assertTrue(abs(m.impactOffsetMm - offset) < 2.0, "Offset ${m.impactOffsetMm} vs $offset")
    }

    @Test
    fun `erkennt Schlag mit bekannten Werten`() {
        val scene = SyntheticScene()
        val rec = run(scene, { SyntheticScene.Swing(35.0, 2.1, -0.5, -4.0, it) }, Vec2(480.0, 200.0), manualBall = true)
        assertEquals(1, rec.shots.size, "rejects=${rec.rejects}")
        assertMeasurement(rec.shots[0], 35.0, 2.1, -0.5, -4.0)
        assertTrue(rec.shots[0].framesUsed >= 2)
        assertEquals(listOf(DetectorState.ARMED, DetectorState.IMPACT, DetectorState.IDLE), rec.states.take(3))
    }

    @Test
    fun `Messung ist unabhaengig von der Phase des Treffers zwischen zwei Bildern`() {
        for (phase in listOf(0.05, 0.3, 0.5, 0.8, 0.97)) {
            val rec = run(SyntheticScene(), { SyntheticScene.Swing(31.0, -4.0, 3.0, 10.0, it) }, Vec2(470.0, 180.0), phase = phase, manualBall = true)
            assertEquals(1, rec.shots.size, "phase=$phase rejects=${rec.rejects}")
            assertMeasurement(rec.shots[0], 31.0, -4.0, 3.0, 10.0)
        }
    }

    @Test
    fun `findet den Ball selbst ueber die Rot-Ebene`() {
        val rec = run(SyntheticScene(), { SyntheticScene.Swing(30.0, 5.0, 2.0, 0.0, it) }, Vec2(470.0, 210.0))
        assertEquals(1, rec.shots.size, "rejects=${rec.rejects}")
        assertMeasurement(rec.shots[0], 30.0, 5.0, 2.0, 0.0)
    }

    @Test
    fun `Rauschen und Linkshaender`() {
        val scene = SyntheticScene(toeSign = -1, noiseSigma = 3.0)
        val rec = run(scene, { SyntheticScene.Swing(33.0, -2.0, -4.0, 8.0, it) }, Vec2(480.0, 190.0), manualBall = true, rightHanded = false)
        assertEquals(1, rec.shots.size, "rejects=${rec.rejects}")
        assertTrue(abs(rec.shots[0].speedMps - 33.0) / 33.0 < 0.02, "Speed ${rec.shots[0].speedMps}")
        assertTrue(abs(rec.shots[0].pathDeg + 2.0) < 1.0, "Pfad ${rec.shots[0].pathDeg}")
        assertTrue(abs(rec.shots[0].faceAngleDeg + 4.0) < 1.5, "Face ${rec.shots[0].faceAngleDeg}")
        assertTrue(abs(rec.shots[0].impactOffsetMm - 8.0) < 3.0, "Offset ${rec.shots[0].impactOffsetMm}")
    }

    @Test
    fun `schraege Kamera mit Homographie`() {
        // Gleiche Welt, aber Bild um 90° gedreht (Ziel zeigt nach oben) und anderer Maßstab
        val scene = SyntheticScene(width = 400, height = 640, mmPerPx = 1.25, targetAngleRad = -Math.PI / 2)
        val ballPx = Vec2(200.0, 150.0)
        val rec = run(scene, { SyntheticScene.Swing(28.0, 3.0, 1.0, -6.0, it) }, ballPx, manualBall = true)
        // Das Ziel liegt bei dieser Drehung "oben", der Schläger kommt von unten: genug Weg bis zum Ball?
        assertEquals(1, rec.shots.size, "rejects=${rec.rejects}")
        assertMeasurement(rec.shots[0], 28.0, 3.0, 1.0, -6.0)
    }

    @Test
    fun `Luftschlag bei dem der Ball liegen bleibt wird verworfen`() {
        val scene = SyntheticScene()
        val rec = run(
            scene, { SyntheticScene.Swing(35.0, 0.0, 0.0, 120.0, it) }, Vec2(480.0, 200.0),
            ballGoneAfterImpact = false, manualBall = true,
        )
        assertTrue(rec.shots.isEmpty())
        assertEquals(listOf(RejectReason.WHIFF), rec.rejects)
        assertEquals(DetectorState.ARMED, rec.states.last(), "danach wieder bereit")
    }

    @Test
    fun `zu wenige Bilder vor dem Treffer werden gemeldet`() {
        // Ball nur 130 mm vom linken Bildrand: Schläger ist vor dem Treffer höchstens einmal sichtbar
        val rec = run(SyntheticScene(), { SyntheticScene.Swing(36.0, 0.0, 0.0, 0.0, it) }, Vec2(130.0, 200.0), manualBall = true)
        assertTrue(rec.shots.isEmpty())
        assertEquals(RejectReason.NOT_ENOUGH_FRAMES, rec.rejects.firstOrNull())
    }

    @Test
    fun `120 fps mit langsamerem Schlag`() {
        val rec = run(SyntheticScene(), { SyntheticScene.Swing(18.0, 1.0, 1.5, 3.0, it) }, Vec2(480.0, 200.0), fps = 120.0, manualBall = true)
        assertEquals(1, rec.shots.size, "rejects=${rec.rejects}")
        assertMeasurement(rec.shots[0], 18.0, 1.0, 1.5, 3.0)
    }

    @Test
    fun `ohne Ball bleibt der Tracker in IDLE`() {
        val scene = SyntheticScene()
        val rec = Recorder()
        val detector = ShotDetector(scene.width, scene.height, scene.calibration, DetectorConfig(), rec)
        repeat(30) { detector.process(scene.render(it / 240.0, null, null, Vec2(0.0, 0.0))) }
        assertEquals(DetectorState.IDLE, detector.state)
        assertNotNull(rec)
    }
}
