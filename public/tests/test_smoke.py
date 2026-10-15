from .helpers import PublicTestCase, hrefs, parse


class SmokeTests(PublicTestCase):
    def test_pages(self):
        r = self.client.get("/")
        print(r.status_code, r.get("Location"))
        r = self.client.get(f"/professeur/{self.teacher.pk}/")
        print(r.status_code)
        page = parse(r)
        print(page.headings)
        print([h for h in hrefs(r)][:40])
        r = self.client.get(self.booking_url(self.slot()))
        print(r.status_code)
        open("/tmp/claude-0/-home-user-Solution-reservation/77977abc-02b1-5548-a9d3-d3938d0484a5/scratchpad/form.html", "w").write(r.content.decode())
        r2 = self.post_booking()
        print(r2.status_code, r2.get("Location"))
        r3 = self.client.get(r2["Location"])
        print(r3.status_code, parse(r3).text[:600])
