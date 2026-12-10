// Present ordered SMIL clips to the shelf player as a single timeline in seconds.
class DaisyAudio {
  constructor(element, book, base) {
    this.element = element;
    this.book = book;
    this.base = base;
    this.index = 0;
    this.pending = 0;
    this.rate = 1;
    this.wantPlay = false;
    this.finished = false;
    this.timer = 0;
  }

  get duration() { return this.book.duration_ms / 1000; }
  get clip() { return this.book.segments[this.index]; }
  get paused() { return !this.wantPlay; }
  get ended() { return this.finished; }
  get seeking() { return this.pending !== null || this.element.seeking; }
  get readyState() { return this.element.readyState; }
  get error() { return this.element.error; }
  get playbackRate() { return this.rate; }
  set playbackRate(value) {
    this.rate = value;
    this.element.playbackRate = value;
    this.schedule();
  }

  get currentTime() {
    if (this.pending !== null) return this.pending / 1000;
    const clip = this.clip;
    const time = Math.max(clip.begin_ms, Math.min(this.element.currentTime * 1000, clip.end_ms));
    return (clip.start_ms + time - clip.begin_ms) / 1000;
  }
  set currentTime(seconds) {
    const ms = Math.max(0, Math.min(this.book.duration_ms, Math.round(seconds * 1000)));
    const index = this.book.segments.findLastIndex(s => s.start_ms <= ms);
    this.switchTo(index, ms, false);
  }

  load() { this.switchTo(0, 0, true); }
  switchTo(index, ms, initial) {
    clearTimeout(this.timer);
    const previous = this.element;
    const media = previous.cloneNode(false);
    media.muted = true;
    previous.replaceWith(media);
    this.element = media;
    previous.pause();
    previous.removeAttribute('src');
    previous.load();
    this.index = index;
    this.pending = ms;
    this.finished = false;
    const clip = this.clip;
    const target = (clip.begin_ms + ms - clip.start_ms) / 1000;
    // Ignore events from a prior seek or a decoder that was just replaced.
    const listen = (event, handler) => media.addEventListener(event, () => {
      if (this.element === media) handler();
    });
    const settled = () => {
      if (this.pending === null || media.seeking) return;
      this.pending = null;
      media.muted = false;
      if (initial) this.onloadedmetadata?.();
      else this.onseeked?.();
      this.schedule();
    };
    listen('loadedmetadata', () => {
      media.playbackRate = this.rate;
      if (Math.abs(media.currentTime - target) > .0005) media.currentTime = target;
      else settled();
    });
    listen('seeked', settled);
    listen('playing', () => { this.onplaying?.(); this.schedule(); });
    listen('pause', () => {
      if (!this.wantPlay || media.ended || media.currentTime * 1000 >= clip.end_ms) return;
      this.wantPlay = false;
      clearTimeout(this.timer);
      this.onpause?.();
    });
    listen('timeupdate', () => {
      if (this.seeking) return;
      this.ontimeupdate?.();
      if (this.wantPlay && media.currentTime * 1000 >= clip.end_ms) this.advance();
    });
    listen('ended', () => { if (this.wantPlay) this.advance(); });
    listen('error', () => { this.wantPlay = false; clearTimeout(this.timer); this.onerror?.(); });
    media.src = this.base + '/tracks/' + clip.track;
    media.load();
    if (this.wantPlay) this.startDecoder().catch(() => {});
  }
  schedule() {
    clearTimeout(this.timer);
    if (!this.wantPlay || this.seeking || this.element.paused) return;
    const remaining = this.clip.end_ms - this.element.currentTime * 1000;
    this.timer = setTimeout(() => {
      if (this.element.currentTime * 1000 >= this.clip.end_ms) this.advance();
      else this.schedule();
    }, Math.max(20, remaining / this.rate));
  }
  advance() {
    if (this.index + 1 < this.book.segments.length) {
      const next = this.index + 1;
      this.switchTo(next, this.book.segments[next].start_ms, false);
    } else {
      this.wantPlay = false;
      this.finished = true;
      clearTimeout(this.timer);
      this.element.pause();
      this.ontimeupdate?.();
      this.onended?.();
    }
  }
  async startDecoder() {
    const media = this.element;
    try { await media.play(); }
    catch (err) {
      if (this.element !== media || !this.wantPlay) return;
      this.wantPlay = false;
      this.onerror?.();
      throw err;
    }
  }
  play() {
    if (this.finished || this.currentTime >= this.duration) this.currentTime = 0;
    this.wantPlay = true;
    return this.startDecoder();
  }
  pause() {
    if (!this.wantPlay) return;
    this.wantPlay = false;
    this.element.pause();
    clearTimeout(this.timer);
    this.onpause?.();
  }
}
