### Back to Business
Draw on some board the various tasks that need to be handled. That would be:
  a. The Boson              - Clean properly
  b. The big container      - frozen
  c. The seismic analysis   - low priority
  d. The height sensor      - CDC sensitivity
  e. The aquarium's structure   - medium priority
  f. The wave maker         - ???
  g. The alternative height sensor  - low priority

### Administrative etc.
1. Seal the comm box in the shed.

### Boson
1. Clean.
2. Complete the documentation of the code.

### Aquarium
1. Clean the shed.
2. Vibration analysis.
3. Understand how to lock the aquarium in place, and width of bridges.

### Wave maker
1. Make the parallelized algorithm work.
2. Review the parts that we have - put a copy of every receipt in the designated folder.
3. Make a complete scheme of the plunger solution.
4. Once we settle on a complete solution, including exact parts, talk to Tomer/Yosi again about it.
5. Reach out to Itsik for construction

### Height sensor
1. Make the parallelized algorithm work.
   1. Compute the amount of time it takes for the CDC export buffer to fill up, and put that into DELAY_LISTEN.
2. Verify that the capacitive gauge satisfies our sensitivity requirements.
3. Prepare a stock of sensors. While doing it, investigate power supply parameters that respect what we can buy cheaply. I.e., prepare sensors with such supplies and test their sensitivity vs. required.
4. Buy a power supply if respective parameters tested well.
5. Plan and build the sensor support system.

### Camera
1. Study camera software.
2. Measure width of container.
3. Order/build mount (including weight) + pitch axis + how to measure the pitch.
4. Verify camera screws fine to mount.

### Possible schedule clashes
I think there should be none. The gauge should be non-intrusive, but the assemble is very simple.

## periodically

### daily note
- what was done
- what is to be done tomorrow

### git
Edit → Add → Commit → Push

This is the project backup workflow. All tracked files, including moved or renamed files, are preserved both locally and on GitHub.

1. Daily / session work
Edit files as needed (code, documentation, data notes).
Add new files or moved files to Git tracking:

    git add <file_or_folder>

or to add everything modified/untracked:

    git add .gitignore README.md docs project_env.sh   // ignore until we have a stable version

2. Commit changes
Commit logically grouped changes with a clear message:

    git commit [--amend] -m "Daily: [changes I've made]"

Commit at the end of each logical task or end-of-day. This keeps your history clean.

3. Push to GitHub
Upload local commits to the online backup:

    git push [--force-with-lease // if --amend was done.]

After this, your local repository and the remote repository are in sync.
GitHub now acts as a full backup of all tracked files and history.

4. Optional: Pull before starting work on another machine
If you work on multiple machines:

git pull

Ensures you have the latest state before editing.

5. Best practices

- Commit small, logical changes rather than massive, vague commits.
- Track only what matters (use .gitignore to skip temporary files, generated data, and .obsidian).
- Do not push large raw data files if they exceed GitHub limits; keep them local or use Git LFS.
Tag stable milestones (optional):

git tag v1.0
git push --tags

תויות לכבלים
הכנת מדריך על הCDC
לצלם ולשלוח לאלימק שיעבירו למוטיקונט את הבליטה בסליל