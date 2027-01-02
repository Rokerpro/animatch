import { Link } from "react-router-dom";
import { PageTitle } from "../components/PageTitle";

/** Describes what the code does. Update it, and the date, when that changes. */
export function PrivacyPage() {
  return (
    <article className="privacy-page">
      <header className="page-header">
        <div>
          <PageTitle lead="Privacy" />
          <p className="page-subtitle">Last updated 2 January 2027</p>
        </div>
      </header>

      <p>
        You can browse, take the quiz and get matches without an account.
        AniMatch has no ads and no third-party analytics.
      </p>

      <h2>Your account</h2>
      <p>
        We store your email address, display name, whether your email is
        confirmed, and your setting for mature titles. Your password is stored
        only as an Argon2 hash, so we cannot read it.
      </p>
      <p>
        If you sign in with Google, we store your name, email address and Google
        account ID. We never see your Google password.
      </p>

      <h2>Your list and taste</h2>
      <p>
        We store the titles on your list with their status, rating and progress,
        the titles you marked as not interested, and your quiz answers and
        picks. If you import a list, we save the titles we could match, not the
        file.
      </p>

      <h2>Activity</h2>
      <p>
        While you are signed in, we record which recommendations we showed you,
        which titles you opened, and your changes to your list. This is used to
        improve recommendations, including by training ranking models. Training
        copies contain lists and activity under a code instead of your name,
        email or account number.
      </p>
      <p>
        Activity is set to be kept for 365 days, after which a clean-up job can
        delete it. Nothing is recorded in this log when you are signed out.
      </p>
      <p>
        We also count how many Ask requests you make each day, to apply the
        weekly limit. We do not store what you typed.
      </p>

      <h2>Taste cards and matches</h2>
      <p>
        These are built from the public MyAnimeList or AniList names someone
        types in, and no account is needed. We store the names and the result,
        such as favourite genres, scores that stand out and suggested titles.
        Anyone with the link can see a card, and anyone with the link can delete
        it. If a card is about you, open it and choose Delete card.
      </p>

      <h2>What we send to others</h2>
      <ul>
        <li>
          <strong>Google Gemini</strong> gets the text you type into the Ask
          box, plus the answers and titles from your last request when you
          refine it. For taste cards it gets genres, themes and one score that
          stands out, not the username. Please leave personal details out of the
          Ask box.
        </li>
        <li>
          <strong>A separate scoring service</strong>, when it is switched on,
          helps rank results. For similar titles it gets title IDs. For your
          personal picks it also gets the titles on your list, with their status
          and rating, your favourite picks from the quiz, and the ones you
          marked as not interested. It does not get your name, email or account
          ID.
        </li>
        <li>
          <strong>MyAnimeList and AniList</strong> get the username you enter
          when you import a list or make a card. AniList also gets the IDs of
          unfinished titles you are watching, to look up the next episode, but
          not who is asking. Cover images load from AniList.
        </li>
        <li>
          <strong>Google Fonts</strong> supplies the fonts, so your browser
          contacts Google when it loads them.
        </li>
        <li>
          <strong>An email provider</strong> delivers confirmation and password
          reset emails.
        </li>
        <li>
          <strong>Sentry</strong> gets technical error reports, only if error
          reporting is switched on. A report can include details of the request
          that failed.
        </li>
      </ul>

      <h2>Hosting</h2>
      <p>
        The site runs on Cloudflare Pages, the API on Render in the United
        States, and the database on Neon. Like any host, they handle your IP
        address when you visit, and it can appear in server logs. We also use it
        to limit how many requests one visitor can make. The logs can also show
        a MyAnimeList username someone enters, or your email address if a
        message to you fails to send.
      </p>

      <h2>Cookies and browser storage</h2>
      <p>
        One cookie keeps you signed in for up to 24 hours and one protects forms
        from forged requests. Signing in with Google uses another to complete
        the sign-in. None are used for advertising.
      </p>
      <p>
        Your browser also keeps your quiz answers, picks, latest results and
        open tabs, so they are there when you come back. Clearing this site’s
        data in your browser removes them.
      </p>

      <h2>Download or delete your data</h2>
      <p>
        In{" "}
        <Link className="text-link" to="/settings">
          Settings
        </Link>{" "}
        you can download your account details, list, quiz answers, hidden
        titles, activity and daily Ask counts as a file. You can also delete
        your account, which removes all of these from our database.
      </p>
      <p>
        Deleting your account does not remove taste cards, because they are not
        tied to an account, or training copies made earlier. Encrypted database
        backups, when switched on, are stored on GitHub for 14 days. This
        project is public, so anyone signed in to GitHub can download the
        encrypted file, but not read it without our passphrase. Deleted data can
        stay in those copies.
      </p>

      <h2>Questions</h2>
      <p>
        Ask on{" "}
        <a
          className="text-link"
          href="https://github.com/Rokerpro/animatch/issues"
          rel="noreferrer"
        >
          GitHub issues
        </a>
        . Anyone can read what is posted there, so please leave out private
        details.
      </p>
    </article>
  );
}
