# status_page_kit samples

A hand check of the kit: `view.json` is a small view, invented data, and `page.html` is the
page the kit draws from it. The drawing code is `render_sample` in
`../tests/test_spk_samples.py`, which uses the kit's public names only, the way a status
page producer does; that suite holds the render equal to `page.html`.

| File | What it is |
| --- | --- |
| `view.json` | The input: a title, a build time, two needs-attention items (one holding `<`, `&` and quotes) and two table rows |
| `page.html` | The output: a two-tab page, Overview and Targets, every time in UTC |

From the repository root with the virtual environment active, render it again and compare:

```bash
python -c 'import sys; sys.path.insert(0, "status_page_kit/tests"); import test_spk_samples as t; sys.stdout.write(t.render_sample(t.load_view()))' | diff - status_page_kit/samples/page.html && echo same
```

It prints `same`. Open `page.html` in a browser to see it: the Overview tab is open, the
Targets tab switches with no script, and the first item shows its `<heap-overflow>` text
as text. After a deliberate change to the kit's markup or style, rewrite `page.html` with
`SPK_SAMPLE_REGENERATE=1 python status_page_kit/tests/test_spk_samples.py` and
read the diff before committing it.
