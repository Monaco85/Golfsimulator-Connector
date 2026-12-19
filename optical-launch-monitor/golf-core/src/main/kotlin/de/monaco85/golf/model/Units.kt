package de.monaco85.golf.model

/** Umrechnungsfaktoren. Intern rechnen Physik und Vision in SI (m, m/s, rad bzw. Grad). */
object Units {
    const val MPS_TO_MPH = 2.2369362920544
    const val M_TO_YD = 1.0936132983377
    const val RPM_TO_RADPS = 2.0 * Math.PI / 60.0

    fun mpsToMph(v: Double) = v * MPS_TO_MPH
    fun mphToMps(v: Double) = v / MPS_TO_MPH
    fun metersToYards(v: Double) = v * M_TO_YD
    fun rpmToRadPerSec(rpm: Double) = rpm * RPM_TO_RADPS
    fun toRadians(deg: Double) = Math.toRadians(deg)
    fun toDegrees(rad: Double) = Math.toDegrees(rad)
}
