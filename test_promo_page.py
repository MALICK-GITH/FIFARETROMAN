"""Tests de la page promo Betwinner forcee avant l'accueil."""

import unittest
from unittest import mock

import fifa1


class PromoPageTest(unittest.TestCase):
    def setUp(self):
        self.client = fifa1.app.test_client()

    def test_home_redirects_to_promo_page_without_cookie(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/promo"))

    def test_home_redirect_keeps_query_parameters(self):
        response = self.client.get("/?sport=real&page=2")
        self.assertEqual(response.status_code, 302)
        location = response.headers["Location"]
        self.assertIn("/promo", location)
        self.assertIn("next=", location)
        self.assertIn("sport", location)

    def test_promo_page_shows_code_and_betwinner_link(self):
        response = self.client.get("/promo")
        self.assertEqual(response.status_code, 200)
        body = response.get_data(as_text=True)
        self.assertIn("SOLIT999", body)
        self.assertIn("https://bwredir.com/3tiC?p=%2Fregistration%2F", body)
        self.assertIn('rel="noopener noreferrer sponsored"', body)
        self.assertIn("/promo/continuer", body)
        self.assertIn("Télécharger l'appli Betwinner", body)
        self.assertIn("5 points de prédiction gratuits", body)
        self.assertIn("et qui effectue un dépôt", body)
        self.assertIn("/static/assets/promo-betwinner-code.webp", body)
        self.assertIn("champ Code promo rempli avec le code SOLIT999", body)
        self.assertNotIn("Set-Cookie", response.headers)
        asset = self.client.get("/static/assets/promo-betwinner-code.webp")
        self.assertEqual(asset.status_code, 200)
        self.assertEqual(asset.mimetype, "image/webp")
        self.assertGreater(len(asset.data), 5000)

    def test_continue_sets_session_cookie_and_redirects(self):
        response = self.client.get("/promo/continuer?next=/coupon")
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/coupon"))
        cookie = response.headers.get("Set-Cookie", "")
        self.assertIn("oracxpred_promo_seen=1", cookie)
        self.assertIn("HttpOnly", cookie)
        self.assertIn("SameSite=Lax", cookie)
        self.assertNotIn("Expires", cookie)
        self.assertNotIn("Max-Age", cookie)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")

    def test_continue_rejects_external_next_target(self):
        for target in ("https://evil.example/", "//evil.example/", "/\\evil"):
            response = self.client.get("/promo/continuer", query_string={"next": target})
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response.headers["Location"], "/")

    def test_promo_page_continue_link_keeps_local_next(self):
        response = self.client.get("/promo?next=/coupon")
        body = response.get_data(as_text=True)
        self.assertIn("/promo/continuer?next=/coupon", body)

    def test_home_served_after_continue_cookie(self):
        with mock.patch.object(fifa1, "fetch_world_matches",
                               return_value=([], False, None, "test")), \
             mock.patch.object(fifa1, "render_template_string",
                               return_value="HOME"):
            self.client.get("/promo/continuer")
            response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_data(as_text=True), "HOME")

    def test_crawler_keeps_home_indexable(self):
        with mock.patch.object(fifa1, "fetch_world_matches",
                               return_value=([], False, None, "test")), \
             mock.patch.object(fifa1, "render_template_string",
                               return_value="HOME"):
            response = self.client.get(
                "/", headers={"User-Agent": "Mozilla/5.0 (compatible; Googlebot/2.1)"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_data(as_text=True), "HOME")

    def test_healthz_not_redirected(self):
        response = self.client.get("/healthz")
        self.assertNotEqual(response.status_code, 302)


if __name__ == "__main__":
    unittest.main()
