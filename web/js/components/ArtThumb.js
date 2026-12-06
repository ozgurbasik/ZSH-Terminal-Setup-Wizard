import * as api from "../api.js";
import { ansiToHtml } from "../ansi.js";

// One library tile: loads the picture (or text) through the token-protected API.
export default {
  props: { kind: String, item: Object, selected: Boolean, isNew: Boolean },
  emits: ["pick", "remove"],
  data() { return { src: "", html: "", failed: false }; },
  async mounted() {
    try {
      if (this.kind === "text") this.html = ansiToHtml(await api.artText(this.item.name));
      else this.src = await api.artBlobUrl(this.kind, this.item.name, this.item.mtime);
    } catch (e) { this.failed = true; }
  },
  template: `
  <div class="thumb" :class="{ sel: selected, fresh: isNew }" tabindex="0" role="button" :aria-pressed="selected ? 'true' : 'false'"
       @click="$emit('pick', item)" @keydown.enter="$emit('pick', item)">
    <div class="img" :class="kind">
      <img v-if="src" :src="src" :alt="item.name" loading="lazy">
      <pre v-else-if="html" class="tiny" v-html="html"></pre>
      <span v-else-if="failed" class="muted small">can't preview</span>
      <span v-else class="sk" style="width:60%;height:50%"></span>
    </div>
    <div class="cap"><span class="nm" :title="item.name">{{ item.name }}</span>
      <span v-if="selected" class="check" aria-label="selected">✓</span>
      <button v-else class="del" :aria-label="'Delete ' + item.name" title="Delete" @click.stop="$emit('remove', item)">✕</button>
    </div>
  </div>`,
};
