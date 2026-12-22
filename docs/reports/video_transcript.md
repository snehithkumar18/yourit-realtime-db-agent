# Full Video Transcription (`2026-12-21 16-36-06.mp4`)

- Detected language: `en` (prob 0.92)
- Duration: 722.8s

---

**[00:18 - 00:42]** Yeah, yeah. Yeah, okay, so maybe which it is recording. Yeah, maybe which version of me actually I learned SQL and I have handled all the database in post-resql

**[00:42 - 01:10]** which is above this. Okay, so that's the experience I have in SQL. So, okay, no, you have this post-resql, right? Yeah. Okay, so like, you know, if you have been sick, not in the basic experience in any relational database model system like post-resql, you can have any database because it's what you will see.

**[01:10 - 01:21]** You can almost see everything is similar. The proof of the coding knowledge, the way data is alternate, that money changes, but out of the net, everything else the same.

**[01:21 - 01:30]** How we are going to manage an administrator on post-resql or everything is going to be the same. Okay, so coming to the point.

**[01:30 - 01:43]** The second task that you'll be handling is you will have a database. Okay, and you can use any sample database that you can download, even if it is, whichever database system you are familiar with, you can use it.

**[01:43 - 01:56]** Like post-resql, MongoDB SQL server, whatever it is, you can take it and use it. What I want is I want a screen or a agent that should be connected to this database.

**[01:56 - 02:07]** Okay. Okay. And what questions you was it should read from the database and answer it's not going to be static.

**[02:07 - 02:24]** Like, you know, it's not going to be like 10 into 20 standard video files that you can chunk it and then load it into the agent's memory and say, okay, this is this is what the knowledge basis and you're going to answer it from the road.

**[02:24 - 02:35]** It will be like that. It will be connected to a database. Initially, the database might be smart, but in few days or few months, the data might be huge.

**[02:35 - 02:46]** For example, when we are doing a POC, the data might be like 20 rows or 30 rows, but after few months, it will be like two like 30 records.

**[02:46 - 03:01]** So the idea should be even in the architecture state itself, we should have this invite. The data is not going to stay small. The data is going to grow on the table size or number of records. The table is going to know.

**[03:01 - 03:08]** So how the agent should be designed? It should be, you know, well designed in the initial stage itself.

**[03:08 - 03:22]** Okay, second, go ahead. When you're putting the agent to handle or correct the database, we have to see that one.

**[03:22 - 03:28]** The database is the only database which is posted on a server.

**[03:28 - 03:40]** Or it can be a multi tenant in the sense in a single server. I will have a database of customer. I will also host the database of customer.

**[03:40 - 03:47]** I will also post database of customer. So now we have three customers, but I'm doing the agent only for customer.

**[03:47 - 03:57]** So any point in time, there should be never a case where the agent gets access to customer via customer CD runs.

**[03:57 - 04:01]** Okay, okay. The goal should be well said.

**[04:01 - 04:15]** Again, within customer, you should define what is the school what they need. That is, for example, these are the things that let's say that the database has 30 teams in it.

**[04:15 - 04:23]** And the table has sensitive information. What is that? Let's live in a sense. Let's consider data of patients.

**[04:23 - 04:36]** I know who's a patient name? What is his name? What is his contact number? What is his parents name? What's name? Something extra? And what is a disease currently? He's currently having what is a fit and platform?

**[04:36 - 04:49]** Now, when we, these are sensory data because according to the government, the data which is counter from the public should should be say confidentiality.

**[04:49 - 05:02]** It should not get leaked out. So when I come to the agent, when I say these are the 20 sensitive tables, the agent should never answer.

**[05:02 - 05:12]** It was still related to those 20 games. It should say like, okay, this is, you know, I cannot answer that.

**[05:12 - 05:17]** Okay, it should not just, okay, if I say like, okay, can you go ahead and find.

**[05:17 - 05:27]** It's related history of innovation, X, Y, Z, and give me what what is his current health condition?

**[05:27 - 05:35]** It should not just go and take the table and say, okay, he is currently having some C shape and then he's undergoing treatment.

**[05:35 - 05:44]** It should not reveal the information. So to that level, the goal should be set. Okay, so let's start with this.

**[05:44 - 05:53]** So again, I'm repeating, currently database to your agent, your agent should have text level and also voice level option.

**[05:53 - 06:00]** So you just move on to type and ask they can type and ask who you just want to voice it, they can voice it.

**[06:00 - 06:04]** And it should fetch the relevant information.

**[06:04 - 06:14]** It should run down. Only we have to keep the inputs in the voice from our output also should be generated in voice.

**[06:14 - 06:19]** I would be in the form of itself. Okay.

**[06:19 - 06:27]** Okay, I would be shown on the screen because users, let's start with the format.

**[06:27 - 06:32]** You know, bring in POC, right? Let's start with the text input itself.

**[06:32 - 06:37]** Then after you will see you look off adding the voice also as an option.

**[06:37 - 06:42]** Okay, so let's start with the minimal version initially.

**[06:42 - 06:50]** So you have a database, you have a lot of data inside it and you're going to be an agent to it.

**[06:50 - 06:57]** Okay, and it should answer any question that, you know that your agent is counted.

**[06:57 - 07:07]** So for example, if your data is having 10 tables and even let's say I add another table.

**[07:07 - 07:14]** So how will your agent read the new table? Let's say your agent is counted and I drop two tables.

**[07:14 - 07:18]** Now we have an agent. So what happens?

**[07:18 - 07:21]** Like in short, just randomly throwing an error.

**[07:21 - 07:26]** Like you know, some fire up for error, a four or four error on the usage screen.

**[07:26 - 07:30]** It should properly handle it saying that, okay, that is not in the scope right now.

**[07:30 - 07:32]** That is not in the narrow knowledge space right now.

**[07:32 - 07:38]** And you know, you have been brought there to the appropriate team and they will get back in.

**[07:38 - 07:41]** So those kind of what should be there?

**[07:41 - 07:43]** Okay.

**[07:43 - 07:44]** Okay.

**[07:44 - 07:48]** So you have a database, you have a agent.

**[07:48 - 07:53]** So what you're going to do, you're randomly making an agent understand what is inside the database.

**[07:53 - 07:55]** A quick tip.

**[07:55 - 07:59]** You should first work on the metadata, metadata in the sense see.

**[07:59 - 08:01]** Yeah, he will do whatever you ask him to do.

**[08:01 - 08:08]** But it should first understand what is the structure or what is the data behind those payments.

**[08:08 - 08:14]** For example, I will have a table called cost one.

**[08:14 - 08:17]** Okay. Now cost one is a little bit silly.

**[08:17 - 08:19]** Like I have to do the hotel business.

**[08:19 - 08:24]** I have a 10 hotels across across different location.

**[08:24 - 08:28]** Like you know, Chennai, Bangalore, Mumbai, Delhi.

**[08:28 - 08:34]** Now, I have a table called like note Chennai hotels.

**[08:34 - 08:37]** And I have a table called.

**[08:37 - 08:44]** Now when I asked like, you know what is the revenue across Chennai hotels?

**[08:44 - 08:48]** Your agent should read only from the Chennai.

**[08:48 - 08:51]** Just because I asked, I asked revenue.

**[08:51 - 08:59]** You should not go ahead and find the column revenue and submit it and bring to them.

**[08:59 - 09:02]** You understood right what I see.

**[09:02 - 09:03]** Right.

**[09:03 - 09:07]** So, yeah, so this is this is the requirement.

**[09:07 - 09:09]** Like a service.

**[09:09 - 09:14]** Repeat the requirement and share me that share a timeline with me.

**[09:14 - 09:21]** And if you have any questions, feel free meeting me on Slack and we will discuss it again.

**[09:21 - 09:25]** Okay. So the database will be updated in real time.

**[09:25 - 09:30]** And some records can be related and can be added.

**[09:30 - 09:36]** And if it's in case like you told like it's adopt patient data.

**[09:36 - 09:41]** One patient data should not be interfere with another patient.

**[09:41 - 09:47]** Like two patients, it should not be coincide when extracting the data.

**[09:47 - 09:53]** And inside one patient, those sensitive data should not be given,

**[09:53 - 09:56]** should not be extracted from those sensitive data.

**[09:56 - 09:59]** So some God real should be there.

**[09:59 - 10:09]** So that these patients data will be separately extracted only according to the user query.

**[10:09 - 10:18]** And also it should be same with the sensitive information of the patient like in case of a patient data.

**[10:18 - 10:21]** What I want to say is absolutely correct.

**[10:21 - 10:22]** Yeah.

**[10:22 - 10:24]** Okay.

**[10:24 - 10:25]** Yeah.

**[10:25 - 10:26]** Okay.

**[10:26 - 10:27]** Yeah.

**[10:27 - 10:30]** So check in the chat timeline.

**[10:30 - 10:36]** So once again, this is the exact workflow that you will follow.

**[10:36 - 10:40]** You know throughout your work period with us.

**[10:40 - 10:43]** Like you know whether I see or not.

**[10:43 - 10:46]** After the discussion, whenever your project is assigned,

**[10:46 - 10:51]** even if you're not explicitly asking for a deadline, you should compact me and say,

**[10:51 - 10:54]** you're doing the requirement and this is the deadline.

**[10:54 - 10:57]** Even if I'm not asking, what is the status?

**[10:57 - 11:03]** If you're stuck anywhere, like, you know, I absolutely love the way you kept communicating with me on the strategy.

**[11:03 - 11:07]** Like, you know, you shared the timeline.

**[11:07 - 11:10]** And like, you know, instead of eating the food,

**[11:10 - 11:15]** you gave an intimate update saying that you are done data is collected and everything.

**[11:15 - 11:17]** At somewhere around one or two, I believe.

**[11:17 - 11:20]** And then you ask for the food to cheat and then four of you are done.

**[11:20 - 11:21]** It's acting.

**[11:21 - 11:22]** How I want you to work.

**[11:22 - 11:24]** Like, you know, complete frame.

**[11:24 - 11:25]** You work on your own.

**[11:25 - 11:26]** We work here.

**[11:26 - 11:27]** Deliver the project.

**[11:27 - 11:29]** After selecting a rapid.

**[11:29 - 11:30]** We all in there.

**[11:30 - 11:31]** Simple.

**[11:31 - 11:32]** Yeah.

**[11:32 - 11:33]** Right.

**[11:33 - 11:34]** Okay.

**[11:34 - 11:35]** Say.

**[11:35 - 11:36]** Good work.

**[11:36 - 11:37]** And.

**[11:37 - 11:38]** Ping me with your ready.

**[11:38 - 11:39]** The second one.

**[11:39 - 11:40]** Yeah.

**[11:40 - 11:41]** Okay.

**[11:41 - 11:42]** Yeah.

**[11:42 - 11:43]** Okay.

**[11:43 - 11:44]** Yeah.

**[11:44 - 11:45]** Okay.

**[11:45 - 11:46]** Yeah.

**[11:46 - 11:47]** Yeah.

**[11:47 - 11:48]** Bye.

**[11:48 - 11:49]** Bye.
