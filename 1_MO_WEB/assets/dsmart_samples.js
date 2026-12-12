// =========================================================================
// 1. LIGHTWEIGHT SAMPLE METADATA STUB (Full demo frames stripped for GitHub)
// =========================================================================
const PRELOADED_SAMPLES = [
  { id: 'sample_1', title: 'CAM-FPV-01 (test 1.mp4)', video: 'test 1.mp4', source: 'test 1.mp4', frame_id: 0 }
];
const PRECOMPUTED_SIGNATURES_16X9 = [];
const SAMPLED_TIMELINE_CARS = {};
const DECODED_SAMPLE_IMAGES = {};
function initPreloadedImages() {
  if (typeof SAMPLE_SIGNATURES_16X9 !== 'undefined' && Array.isArray(PRECOMPUTED_SIGNATURES_16X9)) {
    PRECOMPUTED_SIGNATURES_16X9.forEach((sig, idx) => {
      SAMPLE_SIGNATURES_16X9[idx] = sig;
    });
  }
}
