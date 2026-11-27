async function showCaptions() {
  const response = await fetch("video-timeline.json");
  if (!response.ok) return;
  const timeline = await response.json();
  for (const take of document.querySelectorAll("[data-take]")) {
    const video = take.querySelector("video");
    const caption = take.querySelector("[data-caption]");
    const cues = timeline[take.dataset.take];
    if (!video || !caption || !cues?.length) continue;
    const initial = caption.textContent;
    const update = () => {
      const cue = cues.findLast((step) => step.time <= video.currentTime);
      const text = video.ended ? initial : (cue?.text ?? initial);
      if (caption.textContent !== text) caption.textContent = text;
    };
    for (const name of ["play", "timeupdate", "seeked", "ended"]) {
      video.addEventListener(name, update);
    }
  }
}

// Playback and the static descriptions also work without the timing data.
showCaptions().catch(() => {});
