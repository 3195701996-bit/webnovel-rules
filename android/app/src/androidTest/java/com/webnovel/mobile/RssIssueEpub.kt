package com.webnovel.mobile

import java.net.URI
import java.util.zip.ZipFile
import javax.xml.parsers.DocumentBuilderFactory
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.w3c.dom.Element

/** Read the package, spine and navigation in the actual document returned by DocumentsUI. */
internal fun ZipFile.verifyRssIssue(title: String, grouped: Boolean, articles: List<Pair<IssueFeed, IssueArticle>>) {
    val parser = DocumentBuilderFactory.newInstance().apply { isNamespaceAware = true }.newDocumentBuilder()
    fun xml(path: String) = getInputStream(requireNotNull(getEntry(path)) { "Missing $path" }).use {
        parser.parse(it).documentElement
    }
    fun Element.elements(tag: String): List<Element> {
        val nodes = getElementsByTagNameNS("*", tag)
        return (0 until nodes.length).map { nodes.item(it) as Element }
    }
    fun resolve(base: String, href: String) = URI(base).resolve(href).path
    assertEquals("application/epub+zip", getInputStream(getEntry("mimetype")).bufferedReader().use { it.readText() })
    val opfPath = xml("META-INF/container.xml").elements("rootfile").single().getAttribute("full-path")
    val book = xml(opfPath)
    assertEquals(title, book.elements("metadata").single().elements("title").single().textContent)
    val items = book.elements("manifest").single().elements("item")
    val paths = items.associate { it.getAttribute("id") to resolve(opfPath, it.getAttribute("href")) }
    val spine = book.elements("spine").single().elements("itemref").map { paths.getValue(it.getAttribute("idref")) }
    assertEquals(articles.size, spine.size)
    for ((path, expected) in spine.zip(articles)) {
        val (feed, article) = expected
        val body = xml(path).elements("body").single()
        assertEquals(article.title, body.elements("h1").single().textContent)
        val paragraphs = body.elements("p").map { it.textContent }
        assertTrue("Missing cached body in $path", article.body in paragraphs)
        assertTrue("Missing attribution in $path", paragraphs.any { feed.title in it && "Calibration Office" in it })
        assertTrue("Missing original link in $path", body.elements("a").any { it.getAttribute("href") == article.link })
    }
    val nav = items.single { "nav" in it.getAttribute("properties").split(" ") }
    val navPath = paths.getValue(nav.getAttribute("id"))
    val toc = xml(navPath).elements("nav").single {
        it.getAttributeNS("http://www.idpf.org/2007/ops", "type") == "toc"
    }
    val links = toc.elements("a")
    assertEquals(articles.map { it.second.title }, links.map { it.textContent })
    assertEquals(spine, links.map { resolve(navPath, it.getAttribute("href")) })
    val top = toc.elements("ol").first()
    val groups = top.elements("li").filter { it.parentNode == top }
    if (grouped) {
        val expected = articles.groupBy({ it.first.title }, { it.second.title })
        assertEquals(expected.size, groups.size)
        for ((group, section) in groups.zip(expected.entries)) {
            val list = group.elements("ol").single()
            assertTrue(group.textContent.trimStart().startsWith(section.key))
            assertEquals(section.value, list.elements("a").map { it.textContent })
        }
    } else {
        assertEquals(articles.size, groups.size)
        assertEquals(1, toc.elements("ol").size)
    }
}
