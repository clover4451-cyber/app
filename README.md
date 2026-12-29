# 드라켄밀러 · 장우진 핵심 지표 체커 (GitHub Pages 자동 갱신판)

완성 주소: `https://clover4451-cyber.github.io/app/`

## 초보자용 3분 업로드 방법 (GitHub 웹 화면 기준)

1. **`index.html`, `data.json`, `update_data.py` 올리기**
   - `https://github.com/clover4451-cyber/app` 페이지에서 **Add file → Upload files** 클릭
   - 압축 해제한 `index.html`, `data.json`, `update_data.py` 3개 파일을 드래그해서 올리고 **Commit changes** 클릭

2. **자동 갱신 파일(`.github/workflows/update-data.yml`) 만들기**
   - 웹에서 숨김 폴더(`.github`)는 드래그로 안 올라갈 수 있으므로 직접 생성하는 게 가장 쉽습니다.
   - **Add file → Create new file** 클릭
   - 파일 이름 입력칸에 정확히 아래 경로 입력:
     ```text
     .github/workflows/update-data.yml
     ```
   - 압축 파일 안의 `update-data.yml` 내용을 복사해서 붙여넣고 **Commit changes** 클릭

3. **GitHub Pages 켜기**
   - 저장소 상단 **Settings → Pages** 이동
   - **Source:** `Deploy from a branch`
   - **Branch:** `main` / `/ (root)` 선택 → **Save**
   - 1~2분 뒤 `https://clover4451-cyber.github.io/app/` 접속!

4. **첫 자동 갱신 테스트**
   - 저장소 상단 **Actions** 탭 → **Update Macro Indicator Data** 클릭 → **Run workflow** 실행
   - 이후 하루 2번(한국시간 오전 8:30 / 오후 4:30) 자동으로 `data.json`이 최신 수치로 갱신됩니다.
