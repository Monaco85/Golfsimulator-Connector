package de.monaco85.golf.physics

import kotlin.math.sqrt

/** Kleiner 3D-Vektor. Koordinaten: x = Richtung Ziel, y = oben, z = rechts vom Ziel. */
data class Vec3(val x: Double, val y: Double, val z: Double) {
    operator fun plus(o: Vec3) = Vec3(x + o.x, y + o.y, z + o.z)
    operator fun minus(o: Vec3) = Vec3(x - o.x, y - o.y, z - o.z)
    operator fun times(k: Double) = Vec3(x * k, y * k, z * k)
    infix fun dot(o: Vec3) = x * o.x + y * o.y + z * o.z
    infix fun cross(o: Vec3) = Vec3(y * o.z - z * o.y, z * o.x - x * o.z, x * o.y - y * o.x)
    val length: Double get() = sqrt(this dot this)
    fun normalized(): Vec3 = length.let { if (it < 1e-12) ZERO else this * (1.0 / it) }

    companion object {
        val ZERO = Vec3(0.0, 0.0, 0.0)
    }
}
