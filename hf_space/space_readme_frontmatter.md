<!--
  Hugging Face Space frontmatter — paste this block at the very top of the
  repo-root README.md before `git push space main`. HF Spaces reads its
  config from the FIRST yaml block in README.md.

  Do NOT commit this block to GitHub on the main branch — it makes GitHub's
  README rendering ugly (the YAML appears as raw text on the repo landing
  page). Use a separate `space` branch or rewrite-on-push.

  Recommended workflow:
    git checkout -b space
    cat hf_space/space_readme_frontmatter.md README.md > README.space.md
    mv README.space.md README.md
    git add README.md && git commit -m "HF Space frontmatter"
    git push space space:main
    git checkout main
-->

---
title: Camdy
emoji: 🛠️
colorFrom: indigo
colorTo: pink
sdk: docker
app_port: 8000
pinned: true
license: mit
short_description: Prompt → editable plan → CAD → CAM, in one conversation.
---
